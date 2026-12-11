from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis import get_redis
from app.db.models import UsageEvent
from app.services.grants import EffectiveGrant


class QuotaError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def message_key(user_id: uuid.UUID, agent_id: uuid.UUID) -> str:
    return f"quota:msg:{user_id}:{agent_id}:{datetime.now(UTC):%Y-%m-%d}"


def token_key(user_id: uuid.UUID, agent_id: uuid.UUID) -> str:
    return f"quota:tokens:{user_id}:{agent_id}:{datetime.now(UTC):%Y-%m}"


async def _redis_get(key: str) -> int | None:
    try:
        value = await get_redis().get(key)
    except Exception:
        return None
    return int(value) if value is not None else None


async def messages_used_today(db: AsyncSession, user_id: uuid.UUID, agent_id: uuid.UUID) -> int:
    cached = await _redis_get(message_key(user_id, agent_id))
    if cached is not None:
        return cached
    start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    # A run that failed to start still writes a usage row with no completion
    # tokens. Count only runs that produced an answer, like the live counter,
    # which gives a failed message back.
    count = await db.scalar(
        select(func.count(UsageEvent.id)).where(
            UsageEvent.user_id == user_id,
            UsageEvent.agent_id == agent_id,
            UsageEvent.created_at >= start,
            UsageEvent.completion_tokens > 0,
        )
    )
    return int(count or 0)


async def tokens_used_this_month(db: AsyncSession, user_id: uuid.UUID, agent_id: uuid.UUID) -> int:
    cached = await _redis_get(token_key(user_id, agent_id))
    if cached is not None:
        return cached
    start = datetime.now(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    total = await db.scalar(
        select(func.coalesce(func.sum(UsageEvent.total_tokens), 0)).where(
            UsageEvent.user_id == user_id,
            UsageEvent.agent_id == agent_id,
            UsageEvent.created_at >= start,
        )
    )
    return int(total or 0)


async def precheck(db: AsyncSession, user_id: uuid.UUID, grant: EffectiveGrant) -> None:
    """Reject a run before it starts when the grant or its limits block it."""
    if grant.expired:
        raise QuotaError("grant_expired", "Your access to this agent has expired.")
    if grant.daily_message_limit is not None:
        used = await messages_used_today(db, user_id, grant.agent_id)
        if used >= grant.daily_message_limit:
            raise QuotaError(
                "quota_messages", "You reached the daily message limit for this agent."
            )
    if grant.monthly_token_limit is not None:
        used = await tokens_used_this_month(db, user_id, grant.agent_id)
        if used >= grant.monthly_token_limit:
            raise QuotaError("quota_tokens", "You reached the monthly token limit for this agent.")


async def reserve_message(user_id: uuid.UUID, agent_id: uuid.UUID) -> None:
    """Count the message optimistically; release it when the run fails to start."""
    try:
        redis = get_redis()
        key = message_key(user_id, agent_id)
        await redis.incr(key)
        await redis.expire(key, 60 * 60 * 48)
    except Exception:
        return


async def release_message(user_id: uuid.UUID, agent_id: uuid.UUID) -> None:
    try:
        await get_redis().decr(message_key(user_id, agent_id))
    except Exception:
        return


async def record_tokens(user_id: uuid.UUID, agent_id: uuid.UUID, total: int) -> None:
    if total <= 0:
        return
    try:
        redis = get_redis()
        key = token_key(user_id, agent_id)
        await redis.incrby(key, total)
        await redis.expire(key, 60 * 60 * 24 * 40)
    except Exception:
        return


async def snapshot(db: AsyncSession, user_id: uuid.UUID, grant: EffectiveGrant) -> dict:
    return {
        "messages_used_today": await messages_used_today(db, user_id, grant.agent_id),
        "messages_limit": grant.daily_message_limit,
        "tokens_used_this_month": await tokens_used_this_month(db, user_id, grant.agent_id),
        "tokens_limit": grant.monthly_token_limit,
        "expires_at": grant.expires_at.isoformat() if grant.expires_at else None,
    }


def month_start() -> datetime:
    return datetime.now(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def tomorrow() -> datetime:
    return (datetime.now(UTC) + timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
