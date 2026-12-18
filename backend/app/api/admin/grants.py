from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException

from app.api.errors import to_http
from app.core.rbac import AdminUser, DbSession
from app.schemas import GrantCreate, GrantOut, GrantUpdate
from app.services import grants_admin

router = APIRouter()

_GRANT_STATUS = {"not_found": 404, "grant_exists": 409}


def _http(exc: grants_admin.GrantAdminError) -> HTTPException:
    return to_http(exc, _GRANT_STATUS)


@router.get("/grants", response_model=list[GrantOut])
async def list_grants(
    admin: AdminUser, db: DbSession, agent_id: uuid.UUID | None = None
) -> list[GrantOut]:
    rows = await grants_admin.list_grants(db, agent_id)
    return [GrantOut.model_validate(row) for row in rows]


@router.post("/grants", response_model=GrantOut, status_code=201)
async def create_grant(body: GrantCreate, admin: AdminUser, db: DbSession) -> GrantOut:
    try:
        grant = await grants_admin.create_grant(
            db,
            actor_id=admin.id,
            agent_id=body.agent_id,
            subject_type=body.subject_type,
            user_id=body.user_id,
            group_id=body.group_id,
            daily_message_limit=body.daily_message_limit,
            monthly_token_limit=body.monthly_token_limit,
            expires_at=body.expires_at,
        )
    except grants_admin.GrantAdminError as exc:
        raise _http(exc) from exc
    return GrantOut.model_validate(grant)


@router.patch("/grants/{grant_id}", response_model=GrantOut)
async def update_grant(
    grant_id: uuid.UUID, body: GrantUpdate, admin: AdminUser, db: DbSession
) -> GrantOut:
    try:
        grant = await grants_admin.update_grant(
            db,
            grant_id,
            fields=body.model_fields_set,
            daily_message_limit=body.daily_message_limit,
            monthly_token_limit=body.monthly_token_limit,
            expires_at=body.expires_at,
        )
    except grants_admin.GrantAdminError as exc:
        raise _http(exc) from exc
    return GrantOut.model_validate(grant)


@router.delete("/grants/{grant_id}", status_code=204)
async def delete_grant(grant_id: uuid.UUID, admin: AdminUser, db: DbSession) -> None:
    try:
        await grants_admin.delete_grant(db, grant_id)
    except grants_admin.GrantAdminError as exc:
        raise _http(exc) from exc
