from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from app.core.rbac import AdminUser, DbSession
from app.db.models import Run, RunStep
from app.schemas import RunOut, RunStepOut, UsageSummary
from app.services import usage as usage_service

router = APIRouter()


@router.get("/usage", response_model=UsageSummary)
async def usage_summary(
    admin: AdminUser,
    db: DbSession,
    days: int = 30,
    period: str = "day",
    agent_id: uuid.UUID | None = None,
    exclude_evaluations: bool = False,
) -> UsageSummary:
    since = datetime.now(UTC) - timedelta(days=max(1, min(days, 365)))
    data = await usage_service.summary(
        db,
        period=period,
        since=since,
        agent_id=agent_id,
        exclude_evaluations=exclude_evaluations,
    )
    return UsageSummary(**data)


@router.get("/runs/{run_id}", response_model=RunOut)
async def run_trace(run_id: uuid.UUID, admin: AdminUser, db: DbSession) -> RunOut:
    run = await db.get(Run, run_id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Run not found."},
        )
    steps = (
        await db.scalars(
            select(RunStep).where(RunStep.run_id == run.id).order_by(RunStep.created_at)
        )
    ).all()
    return RunOut(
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
