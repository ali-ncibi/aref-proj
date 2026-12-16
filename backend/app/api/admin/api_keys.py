from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select

from app.core.rbac import AdminUser, DbSession
from app.core.security import generate_api_key
from app.db.models import Agent, ApiKey, UsageEvent
from app.schemas import (
    ApiKeyCreate,
    ApiKeyCreated,
    ApiKeyOut,
    ApiKeyRotate,
    ApiKeyUpdate,
)
from app.services.audit import record
from app.services.public_access import clean_origins
from app.services.quota import month_start

router = APIRouter(prefix="/agents/{agent_id}/api-keys", tags=["admin"])


def _bad(code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail={"code": code, "message": message},
    )


def _not_found(message: str = "Agent not found.") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail={"code": "not_found", "message": message},
    )


async def _agent_or_404(db, agent_id: uuid.UUID) -> Agent:
    agent = await db.get(Agent, agent_id)
    if agent is None:
        raise _not_found()
    return agent


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


async def _usage(
    db, key_ids: list[uuid.UUID]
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
        {key: int(value) for key, value in messages.items()},
        {key: int(value) for key, value in tokens.items()},
    )


def _out(
    row: ApiKey, messages_used: int = 0, tokens_used: int = 0
) -> ApiKeyOut:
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


@router.get("", response_model=list[ApiKeyOut])
async def list_api_keys(
    agent_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> list[ApiKeyOut]:
    await _agent_or_404(db, agent_id)
    rows = (
        await db.scalars(
            select(ApiKey)
            .where(ApiKey.agent_id == agent_id)
            .order_by(ApiKey.created_at.desc())
        )
    ).all()
    messages, tokens = await _usage(db, [row.id for row in rows])
    return [
        _out(row, messages.get(row.id, 0), tokens.get(row.id, 0)) for row in rows
    ]


@router.post("", response_model=ApiKeyCreated, status_code=201)
async def create_api_key(
    agent_id: uuid.UUID, body: ApiKeyCreate, admin: AdminUser, db: DbSession
) -> ApiKeyCreated:
    agent = await _agent_or_404(db, agent_id)
    name = body.name.strip()
    if not name:
        raise _bad("bad_name", "Add a name for this key.")
    try:
        origins = clean_origins(body.allowed_origins)
    except ValueError as exc:
        raise _bad("bad_origin", str(exc)) from exc
    expires_at = _aware(body.expires_at)
    if expires_at is not None and expires_at <= datetime.now(UTC):
        raise _bad("bad_expiry", "The expiry time must be in the future.")

    key, prefix, digest = generate_api_key()
    row = ApiKey(
        agent_id=agent.id,
        name=name,
        key_prefix=prefix,
        key_hash=digest,
        allowed_origins=origins,
        rate_limit_per_minute=body.rate_limit_per_minute,
        daily_message_limit=body.daily_message_limit,
        monthly_token_limit=body.monthly_token_limit,
        expires_at=expires_at,
        is_active=True,
        created_by=admin.id,
    )
    db.add(row)
    await record(
        db,
        admin.email,
        "api_key.created",
        f"{agent.name} / {name}",
        f"prefix: {prefix}; rate: {body.rate_limit_per_minute}/min; "
        f"origins: {', '.join(origins) or 'any'}",
    )
    await db.commit()
    await db.refresh(row)
    return ApiKeyCreated(**_out(row).model_dump(), key=key)


@router.post("/{key_id}/rotate", response_model=ApiKeyCreated)
async def rotate_api_key(
    agent_id: uuid.UUID,
    key_id: uuid.UUID,
    body: ApiKeyRotate,
    admin: AdminUser,
    db: DbSession,
) -> ApiKeyCreated:
    agent = await _agent_or_404(db, agent_id)
    row = await db.get(ApiKey, key_id)
    if row is None or row.agent_id != agent.id:
        raise _not_found("API key not found.")
    now = datetime.now(UTC)
    if not row.is_active:
        raise _bad("key_inactive", "Enable this key before you rotate it.")
    expires_at = _aware(row.expires_at)
    if expires_at is not None and expires_at <= now:
        raise _bad("key_expired", "This key has expired. Create a new key instead.")

    key, prefix, digest = generate_api_key()
    old_prefix = row.key_prefix
    overlap_until = now + timedelta(minutes=body.overlap_minutes)
    row.previous_key_hash = row.key_hash
    row.previous_key_prefix = old_prefix
    row.previous_key_expires_at = overlap_until
    row.key_prefix = prefix
    row.key_hash = digest
    await record(
        db,
        admin.email,
        "api_key.rotated",
        f"{agent.name} / {row.name}",
        f"new prefix: {prefix}; old prefix: {old_prefix}; "
        f"old key valid until {overlap_until.isoformat()}",
    )
    await db.commit()
    await db.refresh(row)
    return ApiKeyCreated(**_out(row).model_dump(), key=key)


@router.patch("/{key_id}", response_model=ApiKeyOut)
async def update_api_key(
    agent_id: uuid.UUID,
    key_id: uuid.UUID,
    body: ApiKeyUpdate,
    admin: AdminUser,
    db: DbSession,
) -> ApiKeyOut:
    agent = await _agent_or_404(db, agent_id)
    row = await db.get(ApiKey, key_id)
    if row is None or row.agent_id != agent.id:
        raise _not_found("API key not found.")
    fields = body.model_fields_set
    changed: list[str] = []

    if "name" in fields:
        if body.name is None or not body.name.strip():
            raise _bad("bad_name", "Add a name for this key.")
        row.name = body.name.strip()
        changed.append("name")
    if "allowed_origins" in fields:
        try:
            row.allowed_origins = clean_origins(body.allowed_origins or [])
        except ValueError as exc:
            raise _bad("bad_origin", str(exc)) from exc
        changed.append("allowed origins")
    if "rate_limit_per_minute" in fields:
        if body.rate_limit_per_minute is None:
            raise _bad("bad_rate_limit", "Set a requests-per-minute limit of 1 or more.")
        row.rate_limit_per_minute = body.rate_limit_per_minute
        changed.append("rate limit")
    if "daily_message_limit" in fields:
        row.daily_message_limit = body.daily_message_limit
        changed.append("daily message limit")
    if "monthly_token_limit" in fields:
        row.monthly_token_limit = body.monthly_token_limit
        changed.append("monthly token limit")
    if "expires_at" in fields:
        # A past time is allowed here: it is a simple way to expire a key now.
        row.expires_at = _aware(body.expires_at)
        changed.append("expiry")
    if "is_active" in fields and body.is_active is not None:
        row.is_active = body.is_active
        changed.append("active" if body.is_active else "disabled")

    if changed:
        await record(
            db,
            admin.email,
            "api_key.updated",
            f"{agent.name} / {row.name}",
            "; ".join(changed),
        )
    await db.commit()
    await db.refresh(row)
    messages, tokens = await _usage(db, [row.id])
    return _out(row, messages.get(row.id, 0), tokens.get(row.id, 0))


@router.delete("/{key_id}", status_code=204)
async def delete_api_key(
    agent_id: uuid.UUID, key_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> None:
    agent = await _agent_or_404(db, agent_id)
    row = await db.get(ApiKey, key_id)
    if row is None or row.agent_id != agent.id:
        raise _not_found("API key not found.")
    await record(
        db,
        admin.email,
        "api_key.deleted",
        f"{agent.name} / {row.name}",
        f"prefix: {row.key_prefix}",
    )
    await db.delete(row)
    await db.commit()

