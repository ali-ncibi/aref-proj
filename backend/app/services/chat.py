from __future__ import annotations

import json
import logging
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.runner import AgentRunner, RunOutcome, organization_for
from app.core.run_config import base_config
from app.core.tenant import scoped_session_factory
from app.db.models import (
    Agent,
    AgentKnowledgeBase,
    AgentVersion,
    ApiKey,
    Conversation,
    Message,
    Run,
    User,
)
from app.llm.gateway import LLMGateway
from app.services import quota, usage
from app.services.grants import EffectiveGrant

log = logging.getLogger(__name__)


def sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


SSE_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


async def load_history(db: AsyncSession, conversation_id: uuid.UUID) -> list[BaseMessage]:
    rows = (
        await db.scalars(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at, Message.id)
        )
    ).all()
    history: list[BaseMessage] = []
    for row in rows:
        if not row.content:
            continue
        if row.role == "user":
            history.append(HumanMessage(content=row.content))
        elif row.role == "assistant":
            history.append(AIMessage(content=row.content))
    return history


async def scopes_for(
    db: AsyncSession, version_id: uuid.UUID
) -> list[tuple[uuid.UUID, uuid.UUID | None]]:
    rows = (
        await db.scalars(
            select(AgentKnowledgeBase).where(AgentKnowledgeBase.agent_version_id == version_id)
        )
    ).all()
    return [(row.knowledge_base_id, row.category_id) for row in rows]


def public_citation(item: dict[str, Any]) -> dict[str, Any]:
    """The citation fields a public visitor may see. No internal document ids."""
    return {
        "title": str(item.get("title") or ""),
        "page": item.get("page"),
        "snippet": str(item.get("snippet") or ""),
        "number": item.get("number"),
    }


def _public_event(event: str, data: dict[str, Any]) -> dict[str, Any] | None:
    """Keep public streams free of tool details and internal error text."""
    if event in ("tool_start", "tool_end"):
        return None
    if event == "citations":
        items = [public_citation(item) for item in data.get("items", [])]
        return {"items": items}
    if event == "error":
        return {
            "code": str(data.get("code") or "run_failed"),
            "message": "The assistant could not answer. Try again later.",
        }
    return data


async def stream_events(
    *,
    db: AsyncSession,
    conversation: Conversation,
    agent: Agent,
    version: AgentVersion,
    content: str,
    user: User | None = None,
    grant: EffectiveGrant | None = None,
    api_key: ApiKey | None = None,
) -> AsyncIterator[tuple[str, dict[str, Any]]]:
    """Run the agent and yield (event, data) pairs.

    The caller checks access, the origin rules and the quota before it starts
    this generator. Internal chat passes a user and grant. The public API passes
    an API key and hides tool details from the stream.
    """
    if user is None and api_key is None:
        raise ValueError("A chat run needs a user or an API key.")
    tenant_id = user.tenant_id if user is not None else api_key.tenant_id
    if tenant_id is None:
        raise ValueError("A chat run needs a tenant.")
    user_id = user.id if user is not None else None
    api_key_id = api_key.id if api_key is not None else None
    actor_id = user_id or api_key_id
    if actor_id is None:  # pragma: no cover - checked above
        raise ValueError("A chat run needs an actor.")
    public_view = api_key is not None
    grant_ids = [str(g) for g in grant.grant_ids] if grant is not None else []

    history = await load_history(db, conversation.id)
    user_message = Message(conversation_id=conversation.id, role="user", content=content)
    db.add(user_message)

    run = Run(
        conversation_id=conversation.id,
        user_id=user_id,
        api_key_id=api_key_id,
        agent_id=agent.id,
        agent_version_id=version.id,
        status="running",
        config_snapshot={
            **base_config(version),
            "grant_ids": grant_ids,
            **({"channel": "public"} if public_view else {}),
        },
    )
    db.add(run)
    await db.commit()
    await db.refresh(run)

    scopes = await scopes_for(db, version.id)
    # The stream opens its own sessions, so they carry the tenant with them.
    session_factory = scoped_session_factory(tenant_id)
    organization = await organization_for(db)
    runner = AgentRunner(
        gateway=LLMGateway(db),
        session_factory=session_factory,
        organization=organization,
    )
    outcome = RunOutcome()
    saved = False
    assistant_id: uuid.UUID | None = None
    snapshot: dict[str, Any] = {}

    try:
        yield (
            "start",
            {
                "run_id": str(run.id),
                "message_id": str(user_message.id),
                "conversation_id": str(conversation.id),
            },
        )

        async for event in runner.stream(
            run_id=run.id,
            agent_id=agent.id,
            version=version,
            user_id=actor_id,
            scopes=scopes,
            thread_id=conversation.id,
            text=content,
            history=history,
            outcome=outcome,
        ):
            name = event["event"]
            data = event["data"]
            if public_view:
                data = _public_event(name, data)
                if data is None:
                    continue
            yield name, data
    except Exception as exc:  # defensive: the runner converts its own errors
        log.exception("Chat stream failed for conversation %s", conversation.id)
        outcome.error = str(exc)
        yield "error", {"code": "run_failed", "message": "The run failed. Try again."}
    finally:
        # Persist the answer, the trace and the usage even if the client left.
        async with session_factory() as session:
            assistant = Message(
                conversation_id=conversation.id,
                role="assistant",
                content=outcome.text,
                tool_calls=outcome.tool_calls,
                citations=outcome.citations,
                run_id=run.id,
            )
            session.add(assistant)
            await session.flush()
            assistant_id = assistant.id
            saved = True

            stored_run = await session.get(Run, run.id)
            if stored_run is not None:
                stored_run.status = "failed" if outcome.error else "succeeded"
                stored_run.error = outcome.error
                stored_run.prompt_tokens = outcome.prompt_tokens
                stored_run.completion_tokens = outcome.completion_tokens
                stored_run.embedding_tokens = outcome.embedding_tokens
                stored_run.finished_at = datetime.now(UTC)

            await usage.record(
                session,
                user_id=user_id,
                api_key_id=api_key_id,
                agent_id=agent.id,
                run_id=run.id,
                prompt_tokens=outcome.prompt_tokens,
                completion_tokens=outcome.completion_tokens,
                embedding_tokens=outcome.embedding_tokens,
            )
            await session.commit()

            if api_key is not None:
                tokens = outcome.prompt_tokens + outcome.completion_tokens
                await quota.record_public_tokens(tenant_id, api_key.id, agent.id, tokens)
                if outcome.error and not outcome.text:
                    await quota.release_public_message(tenant_id, api_key.id, agent.id)
                snapshot = await quota.public_snapshot(session, api_key)
            elif user is not None and grant is not None:
                await quota.record_tokens(
                    user.id, agent.id, outcome.prompt_tokens + outcome.completion_tokens
                )
                if outcome.error and not outcome.text:
                    await quota.release_message(user.id, agent.id)
                snapshot = await quota.snapshot(session, user.id, grant)

    if saved:
        yield "quota", snapshot
        if not outcome.error:
            yield (
                "done",
                {
                    "run_id": str(run.id),
                    "message_id": str(assistant_id) if assistant_id else None,
                    "conversation_id": str(conversation.id),
                },
            )


async def stream_reply(
    *,
    db: AsyncSession,
    user: User | None = None,
    api_key: ApiKey | None = None,
    conversation: Conversation,
    agent: Agent,
    version: AgentVersion,
    grant: EffectiveGrant | None = None,
    content: str,
) -> AsyncIterator[str]:
    """Run the agent and emit SSE frames. The final message is saved in a finally block."""
    async for event, data in stream_events(
        db=db,
        user=user,
        api_key=api_key,
        conversation=conversation,
        agent=agent,
        version=version,
        grant=grant,
        content=content,
    ):
        yield sse(event, data)
