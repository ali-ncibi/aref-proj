from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.run_config import EVALUATION_FIELD, EVALUATION_VALUE
from app.db.models import Run, UsageEvent, User
from app.services.pricing import estimate_cost


async def record(
    db: AsyncSession,
    *,
    user_id: uuid.UUID | None,
    agent_id: uuid.UUID | None,
    run_id: uuid.UUID | None,
    prompt_tokens: int,
    completion_tokens: int,
) -> None:
    total = prompt_tokens + completion_tokens
    db.add(
        UsageEvent(
            user_id=user_id,
            agent_id=agent_id,
            run_id=run_id,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total,
        )
    )
    await db.flush()


def _without_evaluations(stmt: Select) -> Select:
    """Drop token rows that an evaluation wrote, keeping run rows without one."""
    return stmt.outerjoin(Run, Run.id == UsageEvent.run_id).where(
        func.coalesce(Run.config_snapshot[EVALUATION_FIELD].astext, "") != EVALUATION_VALUE
    )


def _not_evaluation():
    """The same filter for a query that already joins Run."""
    return func.coalesce(Run.config_snapshot[EVALUATION_FIELD].astext, "") != EVALUATION_VALUE


def _model_name():
    return Run.config_snapshot["model"].astext


async def summary(
    db: AsyncSession,
    *,
    period: str = "day",
    since: Any = None,
    user_id: uuid.UUID | None = None,
    agent_id: uuid.UUID | None = None,
    exclude_evaluations: bool = False,
) -> dict:
    bucket = func.date_trunc(period, UsageEvent.created_at)
    stmt = (
        select(
            bucket.label("period"),
            func.count(UsageEvent.id),
            func.coalesce(func.sum(UsageEvent.prompt_tokens), 0),
            func.coalesce(func.sum(UsageEvent.completion_tokens), 0),
            func.coalesce(func.sum(UsageEvent.total_tokens), 0),
        )
        .group_by(bucket)
        .order_by(bucket)
    )
    if since is not None:
        stmt = stmt.where(UsageEvent.created_at >= since)
    if user_id is not None:
        stmt = stmt.where(UsageEvent.user_id == user_id)
    if agent_id is not None:
        stmt = stmt.where(UsageEvent.agent_id == agent_id)
    if exclude_evaluations:
        stmt = _without_evaluations(stmt)

    rows = (await db.execute(stmt)).all()
    buckets = [
        {
            "period": row[0].date().isoformat() if period == "day" else row[0].isoformat(),
            "runs": int(row[1]),
            "prompt_tokens": int(row[2]),
            "completion_tokens": int(row[3]),
            "total_tokens": int(row[4]),
        }
        for row in rows
    ]

    model = _model_name()
    totals: dict[str | None, dict] = {}
    total_cost: float | None = None

    by_agent_stmt = (
        select(
            UsageEvent.agent_id,
            model,
            func.count(UsageEvent.id),
            func.coalesce(func.sum(UsageEvent.prompt_tokens), 0),
            func.coalesce(func.sum(UsageEvent.completion_tokens), 0),
            func.coalesce(func.sum(UsageEvent.total_tokens), 0),
        )
        .select_from(UsageEvent)
        .join(Run, Run.id == UsageEvent.run_id, isouter=True)
        .group_by(UsageEvent.agent_id, model)
    )
    if since is not None:
        by_agent_stmt = by_agent_stmt.where(UsageEvent.created_at >= since)
    if agent_id is not None:
        by_agent_stmt = by_agent_stmt.where(UsageEvent.agent_id == agent_id)
    if exclude_evaluations:
        by_agent_stmt = by_agent_stmt.where(_not_evaluation())

    for row in (await db.execute(by_agent_stmt)).all():
        key = str(row[0]) if row[0] else None
        entry = totals.setdefault(
            key, {"agent_id": key, "runs": 0, "total_tokens": 0, "cost_usd": None}
        )
        entry["runs"] += int(row[2])
        entry["total_tokens"] += int(row[5])
        cost = estimate_cost(row[1], int(row[3]), int(row[4]))
        if cost is not None:
            entry["cost_usd"] = (entry["cost_usd"] or 0.0) + cost
            total_cost = (total_cost or 0.0) + cost

    by_agent = sorted(totals.values(), key=lambda item: item["runs"], reverse=True)

    by_user: list[dict] = []
    user_totals: dict[str | None, dict] = {}
    by_user_stmt = (
        select(
            UsageEvent.user_id,
            User.email,
            model,
            func.count(UsageEvent.id),
            func.coalesce(func.sum(UsageEvent.prompt_tokens), 0),
            func.coalesce(func.sum(UsageEvent.completion_tokens), 0),
            func.coalesce(func.sum(UsageEvent.total_tokens), 0),
        )
        .select_from(UsageEvent)
        .join(Run, Run.id == UsageEvent.run_id, isouter=True)
        .join(User, User.id == UsageEvent.user_id, isouter=True)
        .group_by(UsageEvent.user_id, User.email, model)
    )
    if since is not None:
        by_user_stmt = by_user_stmt.where(UsageEvent.created_at >= since)
    if agent_id is not None:
        by_user_stmt = by_user_stmt.where(UsageEvent.agent_id == agent_id)
    if exclude_evaluations:
        by_user_stmt = by_user_stmt.where(_not_evaluation())

    for row in (await db.execute(by_user_stmt)).all():
        key = str(row[0]) if row[0] else None
        entry = user_totals.setdefault(
            key,
            {"user_id": key, "email": row[1] or "", "runs": 0, "total_tokens": 0, "cost_usd": None},
        )
        entry["runs"] += int(row[3])
        entry["total_tokens"] += int(row[6])
        cost = estimate_cost(row[2], int(row[4]), int(row[5]))
        if cost is not None:
            entry["cost_usd"] = (entry["cost_usd"] or 0.0) + cost

    by_user = sorted(user_totals.values(), key=lambda item: item["runs"], reverse=True)

    return {
        "buckets": buckets,
        "total_runs": sum(b["runs"] for b in buckets),
        "total_tokens": sum(b["total_tokens"] for b in buckets),
        "total_cost_usd": total_cost,
        "by_agent": by_agent,
        "by_user": by_user,
    }
