"""Shared agent run lifecycle for chat, playground and evaluations."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.llm.gateway import LLMGateway
from app.core.run_config import base_config
from app.core.run_types import RunOutcome
from app.data.models import Run
from app.data.session import get_sessionmaker
from app.data.tenant import SessionFactory, scoped_session_factory
from app.runtime import AgentRunner
from app.services import usage
from app.services.organization import organization_for
from app.services.runs import step_recorder


@dataclass(frozen=True)
class RunSetup:
    """The per-tenant context that every run needs."""

    session_factory: SessionFactory
    organization: str


async def prepare_run(
    db: AsyncSession, tenant_id: uuid.UUID | None = None
) -> RunSetup:
    """Build the session factory and organization text for one run."""
    session_factory = (
        scoped_session_factory(tenant_id) if tenant_id else get_sessionmaker()
    )
    return RunSetup(
        session_factory=session_factory,
        organization=await organization_for(db),
    )


async def start_run(
    db: AsyncSession,
    *,
    agent_id: uuid.UUID,
    version: Any,
    user_id: uuid.UUID | None = None,
    api_key_id: uuid.UUID | None = None,
    conversation_id: uuid.UUID | None = None,
    snapshot: dict[str, Any] | None = None,
    extra: dict[str, Any] | None = None,
) -> uuid.UUID:
    """Create and commit a running row, returning its id."""
    config = (
        snapshot
        if snapshot is not None
        else {**base_config(version), **(extra or {})}
    )
    run = Run(
        conversation_id=conversation_id,
        user_id=user_id,
        api_key_id=api_key_id,
        agent_id=agent_id,
        agent_version_id=version.id,
        status="running",
        config_snapshot=config,
    )
    db.add(run)
    await db.commit()
    await db.refresh(run)
    return run.id


def _build_runner(
    *,
    db: AsyncSession,
    setup: RunSetup,
    run_id: uuid.UUID,
) -> AgentRunner:
    return AgentRunner(
        gateway=LLMGateway(db),
        session_factory=setup.session_factory,
        organization=setup.organization,
        on_step=step_recorder(setup.session_factory, run_id),
    )


async def stream_run(
    *,
    db: AsyncSession,
    setup: RunSetup,
    run_id: uuid.UUID,
    agent_id: uuid.UUID,
    version: Any,
    user_id: uuid.UUID,
    scopes: list[Any],
    thread_id: uuid.UUID,
    text: str,
    history: list[Any],
    outcome: RunOutcome | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Stream one run and write its result into the supplied outcome."""
    result = outcome if outcome is not None else RunOutcome()
    runner = _build_runner(db=db, setup=setup, run_id=run_id)
    async for event in runner.stream(
        run_id=run_id,
        agent_id=agent_id,
        version=version,
        user_id=user_id,
        scopes=scopes,
        thread_id=thread_id,
        text=text,
        history=history,
        outcome=result,
    ):
        yield event


async def collect_run(
    *,
    db: AsyncSession,
    setup: RunSetup,
    run_id: uuid.UUID,
    agent_id: uuid.UUID,
    version: Any,
    user_id: uuid.UUID,
    scopes: list[Any],
    thread_id: uuid.UUID,
    text: str,
    history: list[Any],
    outcome: RunOutcome | None = None,
) -> RunOutcome:
    """Run without streaming events, for callers that only need the answer."""
    result = outcome if outcome is not None else RunOutcome()
    async for _event in stream_run(
        db=db,
        setup=setup,
        run_id=run_id,
        agent_id=agent_id,
        version=version,
        user_id=user_id,
        scopes=scopes,
        thread_id=thread_id,
        text=text,
        history=history,
        outcome=result,
    ):
        pass
    return result


async def finish_run(
    db: AsyncSession,
    run_id: uuid.UUID,
    outcome: RunOutcome,
    *,
    agent_id: uuid.UUID,
    user_id: uuid.UUID | None = None,
    api_key_id: uuid.UUID | None = None,
    passed: bool | None = None,
    error_override: str | None = None,
) -> Run | None:
    """Save the run result and its usage event in the caller's session."""
    stored = await db.get(Run, run_id)
    if stored is None:
        return None
    stored.status = "failed" if (passed is False or outcome.error) else "succeeded"
    stored.error = error_override if error_override is not None else outcome.error
    stored.prompt_tokens = outcome.prompt_tokens
    stored.completion_tokens = outcome.completion_tokens
    stored.embedding_tokens = outcome.embedding_tokens
    stored.finished_at = datetime.now(UTC)
    await usage.record(
        db,
        user_id=user_id,
        api_key_id=api_key_id,
        agent_id=agent_id,
        run_id=run_id,
        prompt_tokens=outcome.prompt_tokens,
        completion_tokens=outcome.completion_tokens,
        embedding_tokens=outcome.embedding_tokens,
    )
    return stored
