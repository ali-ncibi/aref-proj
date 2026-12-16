"""Public API for published agents.

Every request needs an agent-scoped API key. Limits, origin rules and quotas
apply before a stream starts, so a blocked caller gets an HTTP error with a
useful status and code.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from app.core.public_auth import PublicKey
from app.core.rbac import DbSession
from app.db.models import Agent, AgentVersion, Conversation, Message
from app.schemas import (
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
from app.services import public_access, quota
from app.services.chat import SSE_HEADERS, public_citation, stream_events, stream_reply
from app.services.quota import QuotaError

router = APIRouter(prefix="/public/v1", tags=["public"])


def _error(
    status_code: int, code: str, message: str, headers: dict[str, str] | None = None
) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"code": code, "message": message},
        headers=headers,
    )


async def _published_agent(db, key) -> tuple[Agent, AgentVersion]:
    agent = await db.get(Agent, key.agent_id)
    if (
        agent is None
        or agent.status != "published"
        or agent.published_version_id is None
    ):
        raise _error(status.HTTP_404_NOT_FOUND, "not_published", "This agent is not available.")
    version = await db.get(AgentVersion, agent.published_version_id)
    if version is None:
        raise _error(status.HTTP_404_NOT_FOUND, "not_published", "This agent is not available.")
    return agent, version


async def _visitor_conversation(
    db, conversation_id: uuid.UUID, key, headers: dict[str, str] | None = None
) -> Conversation:
    conversation = await db.get(Conversation, conversation_id)
    if (
        conversation is None
        or conversation.api_key_id != key.id
        or conversation.agent_id != key.agent_id
        or conversation.user_id is not None
    ):
        raise _error(
            status.HTTP_404_NOT_FOUND,
            "conversation_not_found",
            "Conversation not found.",
            headers=headers,
        )
    return conversation


@router.get("/agent", response_model=PublicAgentOut)
async def public_agent(key: PublicKey, db: DbSession) -> PublicAgentOut:
    agent, _ = await _published_agent(db, key)
    return PublicAgentOut(key_id=key.id, name=agent.name, description=agent.description)


@router.get("/conversations/{conversation_id}", response_model=PublicConversationOut)
async def public_conversation(
    conversation_id: uuid.UUID, key: PublicKey, db: DbSession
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
                    [
                        PublicCitation(**public_citation(item))
                        for item in (row.citations or [])
                    ]
                    if is_answer
                    else []
                ),
                feedback=row.feedback if is_answer else "",
            )
        )
    return PublicConversationOut(id=conversation.id, messages=messages)


@router.post("/chat", response_model=PublicChatResponse)
async def public_chat(
    body: PublicChatRequest,
    response: Response,
    key: PublicKey,
    db: DbSession,
):
    text = body.message.strip()
    if not text:
        raise _error(status.HTTP_400_BAD_REQUEST, "empty_message", "Write a message first.")

    rate = await public_access.check_rate_limit(key)
    if not rate.allowed:
        raise _error(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "rate_limited",
            "Too many requests. Try again in a moment.",
            headers={**rate.headers(), "Retry-After": str(rate.retry_after())},
        )

    agent, version = await _published_agent(db, key)

    if body.conversation_id is not None:
        conversation = await _visitor_conversation(
            db, body.conversation_id, key, headers=rate.headers()
        )
        if conversation.agent_version_id != agent.published_version_id:
            raise _error(
                status.HTTP_409_CONFLICT,
                "stale_conversation",
                "This conversation uses an older agent version. Start a new conversation.",
                headers=rate.headers(),
            )
    else:
        conversation = None

    try:
        await quota.public_precheck(db, key)
    except QuotaError as exc:
        headers = rate.headers()
        if exc.code in ("quota_messages", "limit_daily_messages"):
            tomorrow = quota.tomorrow()
            headers["Retry-After"] = str(
                max(1, int((tomorrow - datetime.now(UTC)).total_seconds()))
            )
        raise _error(
            status.HTTP_429_TOO_MANY_REQUESTS, exc.code, exc.message, headers=headers
        ) from exc

    await quota.reserve_public_message(key.tenant_id, key.id, agent.id)
    try:
        if conversation is None:
            first_line = next((line.strip() for line in text.splitlines() if line.strip()), text)
            conversation = Conversation(
                agent_id=agent.id,
                agent_version_id=version.id,
                user_id=None,
                api_key_id=key.id,
                title=first_line[:100] or "Public chat",
            )
            db.add(conversation)
            await db.commit()
            await db.refresh(conversation)
    except Exception:
        await quota.release_public_message(key.tenant_id, key.id, agent.id)
        raise

    if body.stream:
        generator = stream_reply(
            db=db,
            api_key=key,
            conversation=conversation,
            agent=agent,
            version=version,
            content=text,
        )
        return StreamingResponse(
            generator,
            media_type="text/event-stream",
            headers={**SSE_HEADERS, **rate.headers()},
        )

    run_id: uuid.UUID | None = None
    message_id: uuid.UUID | None = None
    answer_parts: list[str] = []
    citations: list[PublicCitation] = []
    quota_out: PublicQuota | None = None
    error: dict | None = None
    async for event, data in stream_events(
        db=db,
        api_key=key,
        conversation=conversation,
        agent=agent,
        version=version,
        content=text,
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
        raise _error(
            status.HTTP_502_BAD_GATEWAY,
            str(error.get("code") or "run_failed"),
            str(error.get("message") or "The assistant could not answer. Try again later."),
            headers=rate.headers(),
        )

    for name, value in rate.headers().items():
        response.headers[name] = value
    return PublicChatResponse(
        conversation_id=conversation.id,
        run_id=run_id,
        message_id=message_id,
        answer="".join(answer_parts),
        citations=citations,
        quota=quota_out,
    )


@router.patch(
    "/conversations/{conversation_id}/messages/{message_id}/feedback",
    response_model=PublicFeedbackOut,
)
async def public_message_feedback(
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    body: PublicFeedbackUpdate,
    key: PublicKey,
    db: DbSession,
) -> PublicFeedbackOut:
    """Save a visitor's mark on an answer from the public chat."""
    await _published_agent(db, key)
    conversation = await _visitor_conversation(db, conversation_id, key)
    message = await db.get(Message, message_id)
    if message is None or message.conversation_id != conversation.id:
        raise _error(status.HTTP_404_NOT_FOUND, "message_not_found", "Message not found.")
    if message.role != "assistant":
        raise _error(status.HTTP_400_BAD_REQUEST, "not_answer", "Only answers can get feedback.")
    if body.feedback == "none":
        message.feedback = ""
        message.feedback_note = ""
        message.feedback_at = None
    else:
        message.feedback = body.feedback
        # The note only explains a bad answer.
        message.feedback_note = body.note.strip() if body.feedback == "down" else ""
        message.feedback_at = datetime.now(UTC)
    await db.commit()
    return PublicFeedbackOut(
        feedback=message.feedback,
        feedback_note=message.feedback_note,
    )
