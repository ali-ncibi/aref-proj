from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import DomainError
from app.core.grants import EffectiveGrant, granted_agents
from app.core.redis import get_redis
from app.core.tenant import current_tenant
from app.db.models import Agent, UsageEvent
from app.services import tenant_limits


class QuotaError(DomainError):
    """A quota or usage limit blocks the request."""


def _scope() -> str:
    """The tenant of the current request. Keys stay apart per tenant."""
    return str(current_tenant() or "none")


def message_key(user_id: uuid.UUID, agent_id: uuid.UUID) -> str:
    return f"quota:{_scope()}:msg:{user_id}:{agent_id}:{datetime.now(UTC):%Y-%m-%d}"


def public_message_key(tenant_id: uuid.UUID, key_id: uuid.UUID, agent_id: uuid.UUID) -> str:
    return f"quota:{tenant_id}:pub:msg:{key_id}:{agent_id}:{datetime.now(UTC):%Y-%m-%d}"


def public_token_key(tenant_id: uuid.UUID, key_id: uuid.UUID, agent_id: uuid.UUID) -> str:
    return f"quota:{tenant_id}:pub:tokens:{key_id}:{agent_id}:{datetime.now(UTC):%Y-%m}"


def token_key(user_id: uuid.UUID, agent_id: uuid.UUID) -> str:
    return f"quota:{_scope()}:tokens:{user_id}:{agent_id}:{datetime.now(UTC):%Y-%m}"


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


@dataclass(frozen=True)
class GrantedAgentUsage:
    """One granted agent with the usage counters the chat shell shows."""

    agent: Agent
    grant: EffectiveGrant
    messages_used_today: int = 0
    tokens_used_this_month: int = 0


async def granted_agents_with_usage(
    db: AsyncSession, user_id: uuid.UUID
) -> list[GrantedAgentUsage]:
    """List a user's agent grants and load only the counters with a limit."""
    out: list[GrantedAgentUsage] = []
    for agent, grant in await granted_agents(db, user_id):
        messages = (
            await messages_used_today(db, user_id, agent.id)
            if grant.daily_message_limit is not None
            else 0
        )
        tokens = (
            await tokens_used_this_month(db, user_id, agent.id)
            if grant.monthly_token_limit is not None
            else 0
        )
        out.append(GrantedAgentUsage(agent, grant, messages, tokens))
    return out


async def precheck(db: AsyncSession, user_id: uuid.UUID, grant: EffectiveGrant) -> None:
    """Reject a run before it starts when the grant or its limits block it."""
    try:
        await tenant_limits.check_usage(db)
    except tenant_limits.TenantLimitReached as exc:
        raise QuotaError(exc.limit, exc.message) from exc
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


async def public_messages_used_today(
    db: AsyncSession, tenant_id: uuid.UUID, key_id: uuid.UUID, agent_id: uuid.UUID
) -> int:
    cached = await _redis_get(public_message_key(tenant_id, key_id, agent_id))
    if cached is not None:
        return cached
    start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    count = await db.scalar(
        select(func.count(UsageEvent.id)).where(
            UsageEvent.api_key_id == key_id,
            UsageEvent.agent_id == agent_id,
            UsageEvent.created_at >= start,
            UsageEvent.completion_tokens > 0,
        )
    )
    return int(count or 0)


async def public_tokens_used_this_month(
    db: AsyncSession, tenant_id: uuid.UUID, key_id: uuid.UUID, agent_id: uuid.UUID
) -> int:
    cached = await _redis_get(public_token_key(tenant_id, key_id, agent_id))
    if cached is not None:
        return cached
    start = datetime.now(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    total = await db.scalar(
        select(func.coalesce(func.sum(UsageEvent.total_tokens), 0)).where(
            UsageEvent.api_key_id == key_id,
            UsageEvent.agent_id == agent_id,
            UsageEvent.created_at >= start,
        )
    )
    return int(total or 0)


async def public_precheck(db: AsyncSession, key) -> None:
    """Reject a public run when the tenant or the key reached a limit."""
    try:
        await tenant_limits.check_usage(db)
    except tenant_limits.TenantLimitReached as exc:
        raise QuotaError(exc.limit, exc.message) from exc
    if key.daily_message_limit is not None:
        used = await public_messages_used_today(db, key.tenant_id, key.id, key.agent_id)
        if used >= key.daily_message_limit:
            raise QuotaError(
                "quota_messages", "This key reached its daily message limit."
            )
    if key.monthly_token_limit is not None:
        used = await public_tokens_used_this_month(db, key.tenant_id, key.id, key.agent_id)
        if used >= key.monthly_token_limit:
            raise QuotaError("quota_tokens", "This key reached its monthly token limit.")


async def reserve_public_message(
    tenant_id: uuid.UUID, key_id: uuid.UUID, agent_id: uuid.UUID
) -> None:
    try:
        redis = get_redis()
        key = public_message_key(tenant_id, key_id, agent_id)
        await redis.incr(key)
        await redis.expire(key, 60 * 60 * 48)
    except Exception:
        return


async def release_public_message(
    tenant_id: uuid.UUID, key_id: uuid.UUID, agent_id: uuid.UUID
) -> None:
    try:
        await get_redis().decr(public_message_key(tenant_id, key_id, agent_id))
    except Exception:
        return


async def record_public_tokens(
    tenant_id: uuid.UUID, key_id: uuid.UUID, agent_id: uuid.UUID, total: int
) -> None:
    if total <= 0:
        return
    try:
        redis = get_redis()
        key = public_token_key(tenant_id, key_id, agent_id)
        await redis.incrby(key, total)
        await redis.expire(key, 60 * 60 * 24 * 40)
    except Exception:
        return


async def public_snapshot(db: AsyncSession, key) -> dict:
    return {
        "messages_used_today": await public_messages_used_today(
            db, key.tenant_id, key.id, key.agent_id
        ),
        "messages_limit": key.daily_message_limit,
        "tokens_used_this_month": await public_tokens_used_this_month(
            db, key.tenant_id, key.id, key.agent_id
        ),
        "tokens_limit": key.monthly_token_limit,
        "expires_at": key.expires_at.isoformat() if key.expires_at else None,
    }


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
