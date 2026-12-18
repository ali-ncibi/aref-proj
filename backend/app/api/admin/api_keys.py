from __future__ import annotations

import uuid

from fastapi import APIRouter

from app.api.deps import AdminUser, DbSession
from app.schemas import (
    ApiKeyCreate,
    ApiKeyCreated,
    ApiKeyOut,
    ApiKeyRotate,
    ApiKeyUpdate,
)
from app.services import api_keys as key_service

router = APIRouter(prefix="/agents/{agent_id}/api-keys", tags=["admin"])


@router.get("", response_model=list[ApiKeyOut])


async def list_api_keys(
    agent_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> list[ApiKeyOut]:
    return await key_service.list_api_keys(db, agent_id)


@router.post("", response_model=ApiKeyCreated, status_code=201)


async def create_api_key(
    agent_id: uuid.UUID, body: ApiKeyCreate, admin: AdminUser, db: DbSession
) -> ApiKeyCreated:
    return await key_service.create_api_key(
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


@router.post("/{key_id}/rotate", response_model=ApiKeyCreated)


async def rotate_api_key(
    agent_id: uuid.UUID,
    key_id: uuid.UUID,
    body: ApiKeyRotate,
    admin: AdminUser,
    db: DbSession,
) -> ApiKeyCreated:
    return await key_service.rotate_api_key(
        db,
        agent_id,
        key_id,
        overlap_minutes=body.overlap_minutes,
        actor_email=admin.email,
    )


@router.patch("/{key_id}", response_model=ApiKeyOut)


async def update_api_key(
    agent_id: uuid.UUID,
    key_id: uuid.UUID,
    body: ApiKeyUpdate,
    admin: AdminUser,
    db: DbSession,
) -> ApiKeyOut:
    return await key_service.update_api_key(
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


@router.delete("/{key_id}", status_code=204)


async def delete_api_key(
    agent_id: uuid.UUID, key_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> None:
    await key_service.delete_api_key(db, agent_id, key_id, actor_email=admin.email)
