"""Agent API key lifecycle and usage use cases."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.public_access import clean_origins
from app.core.errors import DomainError
from app.core.security import generate_api_key
from app.data.models.agents import Agent
from app.data.models.identity import ApiKey
from app.data.models.usage import UsageEvent
from app.schemas.api_keys import ApiKeyCreated, ApiKeyOut
from app.services.audit import record
from app.services.quota import month_start


class ApiKeyError(DomainError):
    """An API key administration request cannot be completed."""

    statuses = {"not_found": 404}


@dataclass
class ApiKeyUsage:
    row: ApiKey
    messages_used: int = 0
    tokens_used: int = 0


def _out(row: ApiKey, messages_used: int = 0, tokens_used: int = 0) -> ApiKeyOut:
    return ApiKeyOut(
        id=row.id,
        agent_id=row.agent_id,
        name=row.name,
        prefix=row.key_prefix,
        previous_prefix=row.previous_key_prefix,
        previous_key_expires_at=row.previous_key_expires_at,
        allowed_origins=list(row.allowed_origins or []),
        rate_limit_per_minute=row.rate_limit_per_minute,
        daily_message_limit=row.daily_message_limit,
        monthly_token_limit=row.monthly_token_limit,
        expires_at=row.expires_at,
        is_active=row.is_active,
        last_used_at=row.last_used_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
        messages_used_today=messages_used,
        tokens_used_this_month=tokens_used,
    )


def _usage_out(usage: ApiKeyUsage) -> ApiKeyOut:
    return _out(usage.row, usage.messages_used, usage.tokens_used)


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


async def _agent_or_404(db: AsyncSession, agent_id: uuid.UUID) -> Agent:
    agent = await db.get(Agent, agent_id)
    if agent is None:
        raise ApiKeyError("not_found", "Agent not found.")
    return agent


async def _key_or_404(db: AsyncSession, agent: Agent, key_id: uuid.UUID) -> ApiKey:
    row = await db.get(ApiKey, key_id)
    if row is None or row.agent_id != agent.id:
        raise ApiKeyError("not_found", "API key not found.")
    return row


async def _usage(
    db: AsyncSession, key_ids: list[uuid.UUID]
) -> tuple[dict[uuid.UUID, int], dict[uuid.UUID, int]]:
    if not key_ids:
        return {}, {}
    now = datetime.now(UTC)
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    messages = dict(
        (
            await db.execute(
                select(UsageEvent.api_key_id, func.count(UsageEvent.id))
                .where(
                    UsageEvent.api_key_id.in_(key_ids),
                    UsageEvent.created_at >= day_start,
                    UsageEvent.completion_tokens > 0,
                )
                .group_by(UsageEvent.api_key_id)
            )
        ).all()
    )
    tokens = dict(
        (
            await db.execute(
                select(UsageEvent.api_key_id, func.coalesce(func.sum(UsageEvent.total_tokens), 0))
                .where(
                    UsageEvent.api_key_id.in_(key_ids),
                    UsageEvent.created_at >= month_start(),
                )
                .group_by(UsageEvent.api_key_id)
            )
        ).all()
    )
    return (
        {key: int(value) for key, value in messages.items() if key is not None},
        {key: int(value) for key, value in tokens.items() if key is not None},
    )


def _clean_origins(values: list[str]) -> list[str]:
    try:
        return clean_origins(values)
    except ValueError as exc:
        raise ApiKeyError("bad_origin", str(exc)) from exc


async def list_api_keys(db: AsyncSession, agent_id: uuid.UUID) -> list[ApiKeyOut]:
    await _agent_or_404(db, agent_id)
    rows = (
        await db.scalars(
            select(ApiKey).where(ApiKey.agent_id == agent_id).order_by(ApiKey.created_at.desc())
        )
    ).all()
    messages, tokens = await _usage(db, [row.id for row in rows])
    return [_out(row, messages.get(row.id, 0), tokens.get(row.id, 0)) for row in rows]


async def create_api_key(
    db: AsyncSession,
    agent_id: uuid.UUID,
    *,
    name: str,
    allowed_origins: list[str],
    rate_limit_per_minute: int,
    daily_message_limit: int | None,
    monthly_token_limit: int | None,
    expires_at: datetime | None,
    actor_id: uuid.UUID,
    actor_email: str,
) -> ApiKeyCreated:
    agent = await _agent_or_404(db, agent_id)
    clean_name = name.strip()
    if not clean_name:
        raise ApiKeyError("bad_name", "Add a name for this key.")
    origins = _clean_origins(allowed_origins)
    expiry = _aware(expires_at)
    if expiry is not None and expiry <= datetime.now(UTC):
        raise ApiKeyError("bad_expiry", "The expiry time must be in the future.")

    key, prefix, digest = generate_api_key()
    row = ApiKey(
        agent_id=agent.id,
        name=clean_name,
        key_prefix=prefix,
        key_hash=digest,
        allowed_origins=origins,
        rate_limit_per_minute=rate_limit_per_minute,
        daily_message_limit=daily_message_limit,
        monthly_token_limit=monthly_token_limit,
        expires_at=expiry,
        is_active=True,
        created_by=actor_id,
    )
    db.add(row)
    await record(
        db,
        actor_email,
        "api_key.created",
        f"{agent.name} / {clean_name}",
        f"prefix: {prefix}; rate: {rate_limit_per_minute}/min; "
        f"origins: {', '.join(origins) or 'any'}",
    )
    await db.commit()
    await db.refresh(row)
    return ApiKeyCreated(**_out(row).model_dump(), key=key)


async def rotate_api_key(
    db: AsyncSession,
    agent_id: uuid.UUID,
    key_id: uuid.UUID,
    *,
    overlap_minutes: int,
    actor_email: str,
) -> ApiKeyCreated:
    agent = await _agent_or_404(db, agent_id)
    row = await _key_or_404(db, agent, key_id)
    now = datetime.now(UTC)
    if not row.is_active:
        raise ApiKeyError("key_inactive", "Enable this key before you rotate it.")
    expires_at = _aware(row.expires_at)
    if expires_at is not None and expires_at <= now:
        raise ApiKeyError("key_expired", "This key has expired. Create a new key instead.")

    key, prefix, digest = generate_api_key()
    old_prefix = row.key_prefix
    overlap_until = now + timedelta(minutes=overlap_minutes)
    row.previous_key_hash = row.key_hash
    row.previous_key_prefix = old_prefix
    row.previous_key_expires_at = overlap_until
    row.key_prefix = prefix
    row.key_hash = digest
    await record(
        db,
        actor_email,
        "api_key.rotated",
        f"{agent.name} / {row.name}",
        f"new prefix: {prefix}; old prefix: {old_prefix}; "
        f"old key valid until {overlap_until.isoformat()}",
    )
    await db.commit()
    await db.refresh(row)
    return ApiKeyCreated(**_out(row).model_dump(), key=key)


async def update_api_key(
    db: AsyncSession,
    agent_id: uuid.UUID,
    key_id: uuid.UUID,
    *,
    fields: set[str],
    name: str | None,
    allowed_origins: list[str] | None,
    rate_limit_per_minute: int | None,
    daily_message_limit: int | None,
    monthly_token_limit: int | None,
    expires_at: datetime | None,
    is_active: bool | None,
    actor_email: str,
) -> ApiKeyOut:
    agent = await _agent_or_404(db, agent_id)
    row = await _key_or_404(db, agent, key_id)
    changed: list[str] = []

    if "name" in fields:
        if name is None or not name.strip():
            raise ApiKeyError("bad_name", "Add a name for this key.")
        row.name = name.strip()
        changed.append("name")
    if "allowed_origins" in fields:
        row.allowed_origins = _clean_origins(allowed_origins or [])
        changed.append("allowed origins")
    if "rate_limit_per_minute" in fields:
        if rate_limit_per_minute is None:
            raise ApiKeyError("bad_rate_limit", "Set a requests-per-minute limit of 1 or more.")
        row.rate_limit_per_minute = rate_limit_per_minute
        changed.append("rate limit")
    if "daily_message_limit" in fields:
        row.daily_message_limit = daily_message_limit
        changed.append("daily message limit")
    if "monthly_token_limit" in fields:
        row.monthly_token_limit = monthly_token_limit
        changed.append("monthly token limit")
    if "expires_at" in fields:
        row.expires_at = _aware(expires_at)
        changed.append("expiry")
    if "is_active" in fields and is_active is not None:
        row.is_active = is_active
        changed.append("active" if is_active else "disabled")

    if changed:
        await record(
            db,
            actor_email,
            "api_key.updated",
            f"{agent.name} / {row.name}",
            "; ".join(changed),
        )
    await db.commit()
    await db.refresh(row)
    messages, tokens = await _usage(db, [row.id])
    return _out(row, messages.get(row.id, 0), tokens.get(row.id, 0))


async def delete_api_key(
    db: AsyncSession,
    agent_id: uuid.UUID,
    key_id: uuid.UUID,
    *,
    actor_email: str,
) -> None:
    agent = await _agent_or_404(db, agent_id)
    row = await _key_or_404(db, agent, key_id)
    await record(
        db,
        actor_email,
        "api_key.deleted",
        f"{agent.name} / {row.name}",
        f"prefix: {row.key_prefix}",
    )
    await db.delete(row)
    await db.commit()
