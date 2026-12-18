from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException

from app.api.errors import to_http
from app.core.rbac import AdminUser, DbSession
from app.db.models import ApiKey
from app.schemas import (
    ApiKeyCreate,
    ApiKeyCreated,
    ApiKeyOut,
    ApiKeyRotate,
    ApiKeyUpdate,
)
from app.services import api_keys as key_service
from app.services.api_keys import ApiKeyError, ApiKeyUsage

router = APIRouter(prefix="/agents/{agent_id}/api-keys", tags=["admin"])

_API_KEY_STATUS = {"not_found": 404}


def _error(exc: ApiKeyError) -> HTTPException:
    return to_http(exc, _API_KEY_STATUS)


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


@router.get("", response_model=list[ApiKeyOut])
async def list_api_keys(
    agent_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> list[ApiKeyOut]:
    try:
        rows = await key_service.list_api_keys(db, agent_id)
    except ApiKeyError as exc:
        raise _error(exc) from exc
    return [_usage_out(row) for row in rows]


@router.post("", response_model=ApiKeyCreated, status_code=201)
async def create_api_key(
    agent_id: uuid.UUID, body: ApiKeyCreate, admin: AdminUser, db: DbSession
) -> ApiKeyCreated:
    try:
        row, key = await key_service.create_api_key(
            db,
            agent_id,
            name=body.name,
            allowed_origins=body.allowed_origins,
            rate_limit_per_minute=body.rate_limit_per_minute,
            daily_message_limit=body.daily_message_limit,
            monthly_token_limit=body.monthly_token_limit,
            expires_at=body.expires_at,
            actor_id=admin.id,
            actor_email=admin.email,
        )
    except ApiKeyError as exc:
        raise _error(exc) from exc
    return ApiKeyCreated(**_out(row).model_dump(), key=key)


@router.post("/{key_id}/rotate", response_model=ApiKeyCreated)
async def rotate_api_key(
    agent_id: uuid.UUID,
    key_id: uuid.UUID,
    body: ApiKeyRotate,
    admin: AdminUser,
    db: DbSession,
) -> ApiKeyCreated:
    try:
        row, key = await key_service.rotate_api_key(
            db,
            agent_id,
            key_id,
            overlap_minutes=body.overlap_minutes,
            actor_email=admin.email,
        )
    except ApiKeyError as exc:
        raise _error(exc) from exc
    return ApiKeyCreated(**_out(row).model_dump(), key=key)


@router.patch("/{key_id}", response_model=ApiKeyOut)
async def update_api_key(
    agent_id: uuid.UUID,
    key_id: uuid.UUID,
    body: ApiKeyUpdate,
    admin: AdminUser,
    db: DbSession,
) -> ApiKeyOut:
    try:
        usage = await key_service.update_api_key(
            db,
            agent_id,
            key_id,
            fields=body.model_fields_set,
            name=body.name,
            allowed_origins=body.allowed_origins,
            rate_limit_per_minute=body.rate_limit_per_minute,
            daily_message_limit=body.daily_message_limit,
            monthly_token_limit=body.monthly_token_limit,
            expires_at=body.expires_at,
            is_active=body.is_active,
            actor_email=admin.email,
        )
    except ApiKeyError as exc:
        raise _error(exc) from exc
    return _usage_out(usage)


@router.delete("/{key_id}", status_code=204)
async def delete_api_key(
    agent_id: uuid.UUID, key_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> None:
    try:
        await key_service.delete_api_key(
            db, agent_id, key_id, actor_email=admin.email
        )
    except ApiKeyError as exc:
        raise _error(exc) from exc
