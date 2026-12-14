from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.run_config import EVALUATION_FIELD, EVALUATION_VALUE
from app.db.models import ProviderConfig, Run, UsageEvent, User

# (input price, output price) per 1M tokens, or None when the default provider has no prices.
LLMPrices = tuple[float, float] | None
# USD per 1M input tokens, or None when the default embedding provider has no price.
EmbeddingPrice = float | None
Prices = tuple[LLMPrices, EmbeddingPrice]


async def record(
    db: AsyncSession,
    *,
    user_id: uuid.UUID | None,
    agent_id: uuid.UUID | None,
    run_id: uuid.UUID | None,
    prompt_tokens: int,
    completion_tokens: int,
    embedding_tokens: int = 0,
) -> None:
    total = prompt_tokens + completion_tokens + embedding_tokens
    db.add(
        UsageEvent(
            user_id=user_id,
            agent_id=agent_id,
            run_id=run_id,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            embedding_tokens=embedding_tokens,
            total_tokens=total,
        )
    )
    await db.flush()


_EVALUATION_FREE = (
    func.coalesce(Run.config_snapshot[EVALUATION_FIELD].astext, "") != EVALUATION_VALUE
)


def _filtered(
    stmt: Select,
    *,
    since: Any,
    user_id: uuid.UUID | None,
    agent_id: uuid.UUID | None,
    exclude_evaluations: bool,
) -> Select:
    if since is not None:
        stmt = stmt.where(UsageEvent.created_at >= since)
    if user_id is not None:
        stmt = stmt.where(UsageEvent.user_id == user_id)
    if agent_id is not None:
        stmt = stmt.where(UsageEvent.agent_id == agent_id)
    if exclude_evaluations:
        stmt = stmt.outerjoin(Run, Run.id == UsageEvent.run_id).where(_EVALUATION_FREE)
    return stmt


async def _prices(db: AsyncSession) -> Prices:
    """Prices of the default LLM and embedding providers, in USD per 1M tokens."""
    llm_row = (
        await db.execute(
            select(ProviderConfig.input_price, ProviderConfig.output_price)
            .where(ProviderConfig.kind == "llm")
            .order_by(ProviderConfig.is_default.desc(), ProviderConfig.created_at.asc())
            .limit(1)
        )
    ).first()
    llm = None
    if llm_row is not None and llm_row[0] is not None and llm_row[1] is not None:
        llm = (float(llm_row[0]), float(llm_row[1]))

    embedding_row = (
        await db.execute(
            select(ProviderConfig.input_price)
            .where(ProviderConfig.kind == "embedding")
            .order_by(ProviderConfig.is_default.desc(), ProviderConfig.created_at.asc())
            .limit(1)
        )
    ).first()
    embedding = None
    if embedding_row is not None and embedding_row[0] is not None:
        embedding = float(embedding_row[0])
    return llm, embedding


def _cost(
    prices: Prices,
    prompt_tokens: int,
    completion_tokens: int,
    embedding_tokens: int = 0,
) -> float | None:
    llm, embedding = prices
    if llm is None and embedding is None:
        return None
    total = 0.0
    if prompt_tokens or completion_tokens:
        if llm is None:
            return None
        total += (prompt_tokens * llm[0] + completion_tokens * llm[1]) / 1_000_000
    if embedding_tokens:
        if embedding is None:
            return None
        total += embedding_tokens * embedding / 1_000_000
    return total


def _runs() -> Any:
    """Count runs, not usage events: ingestion events have no run."""
    return func.count(func.distinct(UsageEvent.run_id))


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
            _runs(),
            func.coalesce(func.sum(UsageEvent.prompt_tokens), 0),
            func.coalesce(func.sum(UsageEvent.completion_tokens), 0),
            func.coalesce(func.sum(UsageEvent.embedding_tokens), 0),
            func.coalesce(func.sum(UsageEvent.total_tokens), 0),
        )
        .group_by(bucket)
        .order_by(bucket)
    )
    stmt = _filtered(
        stmt,
        since=since,
        user_id=user_id,
        agent_id=agent_id,
        exclude_evaluations=exclude_evaluations,
    )
    rows = (await db.execute(stmt)).all()
    buckets = [
        {
            "period": row[0].date().isoformat() if period == "day" else row[0].isoformat(),
            "runs": int(row[1]),
            "prompt_tokens": int(row[2]),
            "completion_tokens": int(row[3]),
            "embedding_tokens": int(row[4]),
            "total_tokens": int(row[5]),
        }
        for row in rows
    ]

    prices = await _prices(db)
    total_cost = _cost(
        prices,
        sum(bucket["prompt_tokens"] for bucket in buckets),
        sum(bucket["completion_tokens"] for bucket in buckets),
        sum(bucket["embedding_tokens"] for bucket in buckets),
    )

    by_agent_stmt = _filtered(
        select(
            UsageEvent.agent_id,
            _runs(),
            func.coalesce(func.sum(UsageEvent.prompt_tokens), 0),
            func.coalesce(func.sum(UsageEvent.completion_tokens), 0),
            func.coalesce(func.sum(UsageEvent.embedding_tokens), 0),
            func.coalesce(func.sum(UsageEvent.total_tokens), 0),
        )
        .where(UsageEvent.agent_id.is_not(None))
        .group_by(UsageEvent.agent_id),
        since=since,
        user_id=user_id,
        agent_id=agent_id,
        exclude_evaluations=exclude_evaluations,
    )

    by_agent = []
    for row in (await db.execute(by_agent_stmt)).all():
        by_agent.append(
            {
                "agent_id": str(row[0]) if row[0] else None,
                "runs": int(row[1]),
                "total_tokens": int(row[5]),
                "cost_usd": _cost(prices, int(row[2]), int(row[3]), int(row[4])),
            }
        )
    by_agent.sort(key=lambda item: item["runs"], reverse=True)

    by_user_stmt = _filtered(
        select(
            UsageEvent.user_id,
            User.email,
            _runs(),
            func.coalesce(func.sum(UsageEvent.prompt_tokens), 0),
            func.coalesce(func.sum(UsageEvent.completion_tokens), 0),
            func.coalesce(func.sum(UsageEvent.embedding_tokens), 0),
            func.coalesce(func.sum(UsageEvent.total_tokens), 0),
        )
        .select_from(UsageEvent)
        .join(User, User.id == UsageEvent.user_id, isouter=True)
        .where(UsageEvent.user_id.is_not(None))
        .group_by(UsageEvent.user_id, User.email),
        since=since,
        user_id=user_id,
        agent_id=agent_id,
        exclude_evaluations=exclude_evaluations,
    )

    by_user = []
    for row in (await db.execute(by_user_stmt)).all():
        by_user.append(
            {
                "user_id": str(row[0]) if row[0] else None,
                "email": row[1] or "",
                "runs": int(row[2]),
                "total_tokens": int(row[6]),
                "cost_usd": _cost(prices, int(row[3]), int(row[4]), int(row[5])),
            }
        )
    by_user.sort(key=lambda item: item["runs"], reverse=True)

    return {
        "buckets": buckets,
        "total_runs": sum(b["runs"] for b in buckets),
        "total_tokens": sum(b["total_tokens"] for b in buckets),
        "embedding_tokens": sum(b["embedding_tokens"] for b in buckets),
        "total_cost_usd": total_cost,
        "by_agent": by_agent,
        "by_user": by_user,
    }
