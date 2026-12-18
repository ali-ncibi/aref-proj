"""Run one agent version from the admin playground."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.runner import AgentRunner, RunOutcome
from app.core.tenant import scoped_session_factory
from app.db.models import Agent, AgentVersion, Run, RunStep, User
from app.db.session import get_sessionmaker
from app.llm.gateway import LLMGateway
from app.llm.vendors import ProviderNotConfigured
from app.schemas import (
    PlaygroundRequest,
    PlaygroundResult,
    QuotaOut,
    RunOut,
    RunStepOut,
)
from app.services import quota, usage
from app.services.agent_config import scopes_for
from app.services.grants import resolve_grant
from app.services.organization import organization_for
from app.services.quota import QuotaError
from app.services.runs import step_recorder


class PlaygroundError(Exception):
    """A playground request cannot run, with the HTTP answer for the API."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


async def run_playground(
    db: AsyncSession,
    agent: Agent,
    draft: AgentVersion,
    body: PlaygroundRequest,
    admin: User,
) -> PlaygroundResult:
    """Count quota, run the draft version, store the trace and return the answer."""
    scopes = await scopes_for(db, draft.id)
    user_id = admin.id
    agent_id = agent.id
    tenant_id = admin.tenant_id

    # The playground counts against the admin's own grant, as chat does.
    grant = await resolve_grant(db, user_id, agent_id)
    if grant is not None:
        try:
            await quota.precheck(db, user_id, grant)
        except QuotaError as exc:
            raise PlaygroundError(403, exc.code, exc.message) from exc
        await quota.reserve_message(user_id, agent_id)

    run = Run(
        user_id=user_id,
        agent_id=agent_id,
        agent_version_id=draft.id,
        status="running",
        config_snapshot={
            "model": draft.model,
            "temperature": draft.temperature,
            "max_tokens": draft.max_tokens,
            "step_cap": draft.step_cap,
            "agent_version": draft.version,
            "playground": True,
        },
    )
    db.add(run)
    await db.commit()
    await db.refresh(run)
    # Keep the id: the rollback below expires the object, and a lazy reload
    # inside a sync attribute access raises MissingGreenlet.
    run_id = run.id
    # The commit expires the draft too; load its fields before the runner reads them.
    await db.refresh(draft)

    session_factory = (
        scoped_session_factory(tenant_id) if tenant_id else get_sessionmaker()
    )
    organization = await organization_for(db)
    runner = AgentRunner(
        gateway=LLMGateway(db),
        session_factory=session_factory,  # type: ignore[arg-type]
        organization=organization,
        on_step=step_recorder(session_factory, run_id),  # type: ignore[arg-type]
    )
    outcome = RunOutcome()
    try:
        async for _event in runner.stream(
            run_id=run_id,
            agent_id=agent_id,
            version=draft,
            user_id=user_id,
            scopes=scopes,
            thread_id=uuid.uuid4(),
            text=body.message,
            history=[],
            outcome=outcome,
        ):
            pass
    except ProviderNotConfigured as exc:
        if grant is not None:
            await quota.release_message(user_id, agent_id)
        raise PlaygroundError(400, "provider_missing", str(exc)) from exc

    if grant is not None and outcome.error and not outcome.text:
        await quota.release_message(user_id, agent_id)

    await db.rollback()
    run = await db.get(Run, run_id)
    if run is not None:
        run.status = "failed" if outcome.error else "succeeded"
        run.error = outcome.error
        run.prompt_tokens = outcome.prompt_tokens
        run.completion_tokens = outcome.completion_tokens
        run.embedding_tokens = outcome.embedding_tokens
        run.finished_at = datetime.now(UTC)
        await db.commit()
        await usage.record(
            db,
            user_id=user_id,
            agent_id=agent_id,
            run_id=run_id,
            prompt_tokens=outcome.prompt_tokens,
            completion_tokens=outcome.completion_tokens,
            embedding_tokens=outcome.embedding_tokens,
        )
        await db.commit()
        await quota.record_tokens(
            user_id, agent_id, outcome.prompt_tokens + outcome.completion_tokens
        )
        steps = (
            await db.scalars(
                select(RunStep).where(RunStep.run_id == run.id).order_by(RunStep.created_at)
            )
        ).all()
        run_out = RunOut(
            id=run.id,
            status=run.status,
            error=run.error,
            prompt_tokens=run.prompt_tokens,
            completion_tokens=run.completion_tokens,
            embedding_tokens=run.embedding_tokens,
            latency_ms=run.latency_ms,
            started_at=run.started_at,
            finished_at=run.finished_at,
            steps=[RunStepOut.model_validate(step) for step in steps],
        )
    else:  # pragma: no cover - the run row always exists
        run_out = RunOut(
            id=uuid.uuid4(),
            status="failed",
            prompt_tokens=0,
            completion_tokens=0,
            latency_ms=0,
            started_at=datetime.now(UTC),
        )

    return PlaygroundResult(answer=outcome.text, citations=outcome.citations, run=run_out)


async def agent_quota(
    db: AsyncSession, user_id: uuid.UUID, agent_id: uuid.UUID
) -> QuotaOut:
    """The admin's own usage for this agent, shown in the playground."""
    grant = await resolve_grant(db, user_id, agent_id)
    if grant is None:
        return QuotaOut(messages_used_today=0, tokens_used_this_month=0)
    return QuotaOut(**await quota.snapshot(db, user_id, grant))


async def agent_runs(db: AsyncSession, agent_id: uuid.UUID) -> list[RunOut]:
    """The latest runs of one agent, with their saved trace steps."""
    runs = (
        await db.scalars(
            select(Run).where(Run.agent_id == agent_id).order_by(Run.started_at.desc()).limit(25)
        )
    ).all()
    steps: list[RunStep] = []
    if runs:
        steps = list(
            (
                await db.scalars(
                    select(RunStep)
                    .where(RunStep.run_id.in_([r.id for r in runs]))
                    .order_by(RunStep.created_at)
                )
            ).all()
        )
    by_run: dict[uuid.UUID, list[RunStepOut]] = {}
    for step in steps:
        by_run.setdefault(step.run_id, []).append(RunStepOut.model_validate(step))
    return [
        RunOut(
            id=run.id,
            status=run.status,
            error=run.error,
            prompt_tokens=run.prompt_tokens,
            completion_tokens=run.completion_tokens,
            embedding_tokens=run.embedding_tokens,
            latency_ms=run.latency_ms,
            started_at=run.started_at,
            finished_at=run.finished_at,
            steps=by_run.get(run.id, []),
        )
        for run in runs
    ]
