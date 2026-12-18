from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.run_config import EVALUATION_FIELD
from app.core.tenant import reset_scope, set_tenant, tenant_ids
from app.db.models import ProviderConfig, Run, UsageEvent, User
from app.db.session import get_sessionmaker
from app.services.quota import public_token_key, token_key

# (input price, output price) per 1M tokens, or None when the LLM row has no prices.
LLMPrices = tuple[float, float] | None
# USD per 1M input tokens, or None when the embedding row has no price.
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
    api_key_id: uuid.UUID | None = None,
) -> None:
    total = prompt_tokens + completion_tokens + embedding_tokens
    db.add(
        UsageEvent(
            user_id=user_id,
            api_key_id=api_key_id,
            agent_id=agent_id,
            run_id=run_id,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            embedding_tokens=embedding_tokens,
            total_tokens=total,
        )
    )
    await db.flush()


_EVALUATION_FREE = func.coalesce(
    Run.config_snapshot[EVALUATION_FIELD].as_boolean(), False
).is_not(True)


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
    """Prices of the LLM and embedding provider rows, in USD per 1M tokens."""
    llm_row = (
        await db.execute(
            select(ProviderConfig.input_price, ProviderConfig.output_price)
            .where(ProviderConfig.kind == "llm")
            .limit(1)
        )
    ).first()
    llm = None
    if llm_row is not None:
        input_price, output_price = llm_row[0], llm_row[1]
        if input_price is not None and output_price is not None:
            llm = (float(input_price), float(output_price))

    embedding_row = (
        await db.execute(
            select(ProviderConfig.input_price)
            .where(ProviderConfig.kind == "embedding")
            .limit(1)
        )
    ).first()
    embedding = None
    if embedding_row is not None:
        price = embedding_row[0]
        if price is not None:
            embedding = float(price)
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


async def refresh_redis_counters(redis: Any) -> int:
    """Refill the Redis token counters from Postgres. Postgres stays the truth."""
    start = datetime.now(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    refreshed = 0
    async with get_sessionmaker()() as db:
        try:
            # One pass per tenant: the roll-up query sees only that tenant.
            for tenant in await tenant_ids(db):
                await set_tenant(db, tenant)
                rows = (
                    await db.execute(
                        select(
                            UsageEvent.user_id,
                            UsageEvent.agent_id,
                            func.coalesce(func.sum(UsageEvent.total_tokens), 0),
                        )
                        .where(UsageEvent.created_at >= start)
                        .group_by(UsageEvent.user_id, UsageEvent.agent_id)
                    )
                ).all()
                for user_id, agent_id, total in rows:
                    if user_id is None or agent_id is None:
                        continue
                    key = token_key(user_id, agent_id)
                    await redis.set(
                        key, int(total), ex=settings.usage_rollup_ttl_days * 86400
                    )
                    refreshed += 1
                public_rows = (
                    await db.execute(
                        select(
                            UsageEvent.api_key_id,
                            UsageEvent.agent_id,
                            func.coalesce(func.sum(UsageEvent.total_tokens), 0),
                        )
                        .where(
                            UsageEvent.created_at >= start,
                            UsageEvent.api_key_id.is_not(None),
                            UsageEvent.agent_id.is_not(None),
                        )
                        .group_by(UsageEvent.api_key_id, UsageEvent.agent_id)
                    )
                ).all()
                for key_id, agent_id, total in public_rows:
                    if key_id is None or agent_id is None:
                        continue
                    key = public_token_key(tenant, key_id, agent_id)
                    await redis.set(
                        key, int(total), ex=settings.usage_rollup_ttl_days * 86400
                    )
                    refreshed += 1
        finally:
            await reset_scope(db)
    return refreshed
