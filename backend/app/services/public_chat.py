"""Public chat use cases for agents that have an agent-scoped API key."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters import public_access
from app.core.errors import DomainError
from app.data.models.agents import Agent, AgentVersion
from app.data.models.conversations import Conversation, Message
from app.data.models.identity import ApiKey
from app.schemas.public import (
    PublicAgentOut,
    PublicChatRequest,
    PublicChatResponse,
    PublicCitation,
    PublicConversationOut,
    PublicFeedbackOut,
    PublicFeedbackUpdate,
    PublicMessage,
    PublicQuota,
)
from app.services import quota
from app.services.chat import public_citation, stream_events
from app.services.conversations import (
    ConversationError,
    MessageNotFoundError,
    NotAnswerError,
    create_public_conversation,
    get_visitor_conversation,
)
from app.services.conversations import set_message_feedback as save_message_feedback
from app.services.quota import QuotaError


class PublicChatError(DomainError):
    """A public chat request is blocked or cannot finish."""

    statuses = {
        "not_published": 404,
        "empty_message": 400,
        "rate_limited": 429,
        "stale_conversation": 409,
        "conversation_not_found": 404,
        "not_found": 404,
        "quota_messages": 429,
        "quota_tokens": 429,
        "limit_daily_messages": 429,
        "limit_monthly_tokens": 429,
        "limit_storage": 429,
        "limit_users": 429,
        "message_not_found": 404,
        "not_answer": 400,
    }
    default_status = 502


@dataclass
class PublicChatPlan:
    """A checked public chat request, ready to run."""

    rate_headers: dict[str, str]
    conversation: Conversation
    agent: Agent
    version: AgentVersion
    text: str


@dataclass
class PublicChatResult:
    """A finished non-streaming public answer and the response headers."""

    response: PublicChatResponse
    headers: dict[str, str]


async def _published_agent(db: AsyncSession, key: ApiKey) -> tuple[Agent, AgentVersion]:
    agent = await db.get(Agent, key.agent_id)
    if agent is None or agent.status != "published" or agent.published_version_id is None:
        raise PublicChatError("not_published", "This agent is not available.")
    version = await db.get(AgentVersion, agent.published_version_id)
    if version is None:
        raise PublicChatError("not_published", "This agent is not available.")
    return agent, version


async def _visitor_conversation(
    db: AsyncSession,
    conversation_id: uuid.UUID,
    key: ApiKey,
    headers: dict[str, str] | None = None,
) -> Conversation:
    try:
        return await get_visitor_conversation(db, conversation_id, key)
    except ConversationError as exc:
        raise PublicChatError(exc.code, exc.message, headers=headers) from exc


async def agent_info(db: AsyncSession, key: ApiKey) -> PublicAgentOut:
    agent, _ = await _published_agent(db, key)
    return PublicAgentOut(key_id=key.id, name=agent.name, description=agent.description)


async def conversation_messages(
    db: AsyncSession, key: ApiKey, conversation_id: uuid.UUID
) -> PublicConversationOut:
    """Return the visitor's messages so a new tab can show the same chat."""
    await _published_agent(db, key)
    conversation = await _visitor_conversation(db, conversation_id, key)
    rows = (
        await db.scalars(
            select(Message)
            .where(
                Message.conversation_id == conversation.id,
                Message.role.in_(("user", "assistant")),
            )
            .order_by(Message.created_at, Message.id)
        )
    ).all()
    messages: list[PublicMessage] = []
    for row in rows:
        content = row.content or ""
        if not content.strip():
            continue
        is_answer = row.role == "assistant"
        messages.append(
            PublicMessage(
                id=row.id,
                role="assistant" if is_answer else "user",
                content=content,
                citations=(
                    [PublicCitation(**public_citation(item)) for item in (row.citations or [])]
                    if is_answer
                    else []
                ),
                feedback=row.feedback if is_answer else "",
            )
        )
    return PublicConversationOut(id=conversation.id, messages=messages)


async def prepare_chat(db: AsyncSession, key: ApiKey, body: PublicChatRequest) -> PublicChatPlan:
    """Check limits, origin rules and quotas before a stream starts."""
    text = body.message.strip()
    if not text:
        raise PublicChatError("empty_message", "Write a message first.")

    rate = await public_access.check_rate_limit(key)
    if not rate.allowed:
        raise PublicChatError(
            "rate_limited",
            "Too many requests. Try again in a moment.",
            headers={**rate.headers(), "Retry-After": str(rate.retry_after())},
        )

    agent, version = await _published_agent(db, key)

    conversation: Conversation | None = None
    if body.conversation_id is not None:
        conversation = await _visitor_conversation(
            db, body.conversation_id, key, headers=rate.headers()
        )
        if conversation.agent_version_id != agent.published_version_id:
            raise PublicChatError(
                "stale_conversation",
                "This conversation uses an older agent version. Start a new conversation.",
                headers=rate.headers(),
            )

    try:
        await quota.public_precheck(db, key)
    except QuotaError as exc:
        headers = rate.headers()
        if exc.code in ("quota_messages", "limit_daily_messages"):
            tomorrow = quota.tomorrow()
            headers["Retry-After"] = str(
                max(1, int((tomorrow - datetime.now(UTC)).total_seconds()))
            )
        raise PublicChatError(exc.code, exc.message, headers=headers) from exc

    await quota.reserve_public_message(key.tenant_id, key.id, agent.id)
    try:
        if conversation is None:
            conversation = await create_public_conversation(
                db, key=key, agent=agent, version_id=version.id, text=text
            )
    except Exception:
        await quota.release_public_message(key.tenant_id, key.id, agent.id)
        raise

    return PublicChatPlan(
        rate_headers=rate.headers(),
        conversation=conversation,
        agent=agent,
        version=version,
        text=text,
    )


async def complete_chat(db: AsyncSession, key: ApiKey, plan: PublicChatPlan) -> PublicChatResult:
    """Run the agent to completion and collect one non-streaming answer."""
    run_id: uuid.UUID | None = None
    message_id: uuid.UUID | None = None
    answer_parts: list[str] = []
    citations: list[PublicCitation] = []
    quota_out: PublicQuota | None = None
    error: dict | None = None
    async for event, data in stream_events(
        db=db,
        api_key=key,
        conversation=plan.conversation,
        agent=plan.agent,
        version=plan.version,
        content=plan.text,
    ):
        if event == "start":
            target = data.get("run_id")
            if target:
                run_id = uuid.UUID(str(target))
        elif event == "token":
            answer_parts.append(str(data.get("text") or ""))
        elif event == "citations":
            citations = [PublicCitation(**item) for item in data.get("items", [])]
        elif event == "quota":
            if data:
                quota_out = PublicQuota(**data)
        elif event == "done":
            target = data.get("run_id")
            if target:
                run_id = uuid.UUID(str(target))
            target = data.get("message_id")
            if target:
                message_id = uuid.UUID(str(target))
        elif event == "error":
            error = data

    if error is not None:
        raise PublicChatError(
            str(error.get("code") or "run_failed"),
            str(error.get("message") or "The assistant could not answer. Try again later."),
            headers=plan.rate_headers,
        )

    return PublicChatResult(
        response=PublicChatResponse(
            conversation_id=plan.conversation.id,
            run_id=run_id,
            message_id=message_id,
            answer="".join(answer_parts),
            citations=citations,
            quota=quota_out,
        ),
        headers=plan.rate_headers,
    )


async def save_feedback(
    db: AsyncSession,
    key: ApiKey,
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    body: PublicFeedbackUpdate,
) -> PublicFeedbackOut:
    """Save a visitor's mark on an answer from the public chat."""
    await _published_agent(db, key)
    conversation = await _visitor_conversation(db, conversation_id, key)
    try:
        message = await save_message_feedback(
            db,
            conversation=conversation,
            message_id=message_id,
            feedback=body.feedback,
            note=body.note,
        )
    except MessageNotFoundError as exc:
        raise PublicChatError("message_not_found", "Message not found.") from exc
    except NotAnswerError as exc:
        raise PublicChatError("not_answer", "Only answers can get feedback.") from exc
    return PublicFeedbackOut(
        feedback=message.feedback,
        feedback_note=message.feedback_note,
    )
