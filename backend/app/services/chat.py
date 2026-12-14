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

from app.agents.runner import AgentRunner, RunOutcome
from app.core.run_config import base_config
from app.db.models import (
    Agent,
    AgentKnowledgeBase,
    AgentVersion,
    Conversation,
    Message,
    Run,
    User,
)
from app.db.session import get_sessionmaker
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


async def stream_reply(
    *,
    db: AsyncSession,
    user: User,
    conversation: Conversation,
    agent: Agent,
    version: AgentVersion,
    grant: EffectiveGrant,
    content: str,
) -> AsyncIterator[str]:
    """Run the agent and emit SSE frames. The final message is saved in a finally block.

    The caller checks the grant and the quota before it starts this generator.
    """

    history = await load_history(db, conversation.id)
    user_message = Message(conversation_id=conversation.id, role="user", content=content)
    db.add(user_message)

    run = Run(
        conversation_id=conversation.id,
        user_id=user.id,
        agent_id=agent.id,
        agent_version_id=version.id,
        status="running",
        config_snapshot={
            **base_config(version),
            "grant_ids": [str(g) for g in grant.grant_ids],
        },
    )
    db.add(run)
    await db.commit()
    await db.refresh(run)

    scopes = await scopes_for(db, version.id)
    session_factory = get_sessionmaker()
    runner = AgentRunner(gateway=LLMGateway(db), session_factory=session_factory)
    outcome = RunOutcome()
    saved = False

    try:
        yield sse("start", {"run_id": str(run.id), "message_id": str(user_message.id)})

        async for event in runner.stream(
            run_id=run.id,
            agent_id=agent.id,
            version=version,
            user_id=user.id,
            scopes=scopes,
            thread_id=conversation.id,
            text=content,
            history=history,
            outcome=outcome,
        ):
            yield sse(event["event"], event["data"])
    except Exception as exc:  # defensive: the runner converts its own errors
        log.exception("Chat stream failed for conversation %s", conversation.id)
        outcome.error = str(exc)
        yield sse("error", {"code": "run_failed", "message": "The run failed. Try again."})
    finally:
        # 2. Persist the answer, the trace and the usage even if the client left.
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
                user_id=user.id,
                agent_id=agent.id,
                run_id=run.id,
                prompt_tokens=outcome.prompt_tokens,
                completion_tokens=outcome.completion_tokens,
                embedding_tokens=outcome.embedding_tokens,
            )
            await session.commit()

            await quota.record_tokens(
                user.id, agent.id, outcome.prompt_tokens + outcome.completion_tokens
            )
            if outcome.error and not outcome.text:
                await quota.release_message(user.id, agent.id)
            snapshot = await quota.snapshot(session, user.id, grant)

    if saved:
        yield sse("quota", snapshot)
        if not outcome.error:
            yield sse("done", {"run_id": str(run.id)})
