from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException

from app.api.errors import to_http
from app.core.rbac import AdminUser, DbSession
from app.schemas import GroupCreate, GroupMembers, GroupOut, UserCreate, UserOut, UserUpdate
from app.services import identity

router = APIRouter()

_IDENTITY_STATUS = {
    "not_found": 404,
    "limit_reached": 403,
    "duplicate_email": 409,
}


def _http(exc: identity.IdentityError) -> HTTPException:
    return to_http(exc, _IDENTITY_STATUS)


@router.get("/users", response_model=list[UserOut])
async def list_users(admin: AdminUser, db: DbSession) -> list[UserOut]:
    return [UserOut.model_validate(row) for row in await identity.list_users(db)]


@router.post("/users", response_model=UserOut, status_code=201)
async def create_user(body: UserCreate, admin: AdminUser, db: DbSession) -> UserOut:
    try:
        user = await identity.create_user(
            db,
            email=str(body.email),
            name=body.name,
            role=body.role,
            password=body.password,
        )
    except identity.IdentityError as exc:
        raise _http(exc) from exc
    return UserOut.model_validate(user)


@router.patch("/users/{user_id}", response_model=UserOut)
async def update_user(
    user_id: uuid.UUID, body: UserUpdate, admin: AdminUser, db: DbSession
) -> UserOut:
    try:
        user = await identity.update_user(
            db,
            actor=admin,
            user_id=user_id,
            name=body.name,
            role=body.role,
            is_active=body.is_active,
            password=body.password,
        )
    except identity.IdentityError as exc:
        raise _http(exc) from exc
    return UserOut.model_validate(user)


@router.delete("/users/{user_id}", status_code=204)
async def delete_user(user_id: uuid.UUID, admin: AdminUser, db: DbSession) -> None:
    try:
        await identity.delete_user(db, actor=admin, user_id=user_id)
    except identity.IdentityError as exc:
        raise _http(exc) from exc


@router.get("/groups", response_model=list[GroupOut])
async def list_groups(admin: AdminUser, db: DbSession) -> list[GroupOut]:
    return [GroupOut.model_validate(row) for row in await identity.list_groups(db)]


@router.post("/groups", response_model=GroupOut, status_code=201)
async def create_group(body: GroupCreate, admin: AdminUser, db: DbSession) -> GroupOut:
    group = await identity.create_group(
        db, name=body.name, description=body.description
    )
    return GroupOut.model_validate(group)


@router.patch("/groups/{group_id}", response_model=GroupOut)
async def update_group(
    group_id: uuid.UUID, body: GroupCreate, admin: AdminUser, db: DbSession
) -> GroupOut:
    try:
        group = await identity.update_group(
            db, group_id, name=body.name, description=body.description
        )
    except identity.IdentityError as exc:
        raise _http(exc) from exc
    return GroupOut.model_validate(group)


@router.delete("/groups/{group_id}", status_code=204)
async def delete_group(group_id: uuid.UUID, admin: AdminUser, db: DbSession) -> None:
    try:
        await identity.delete_group(db, group_id)
    except identity.IdentityError as exc:
        raise _http(exc) from exc


@router.get("/groups/{group_id}/members", response_model=list[UserOut])
async def group_members(
    group_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> list[UserOut]:
    try:
        rows = await identity.group_members(db, group_id)
    except identity.IdentityError as exc:
        raise _http(exc) from exc
    return [UserOut.model_validate(row) for row in rows]


@router.put("/groups/{group_id}/members", response_model=list[UserOut])
async def set_group_members(
    group_id: uuid.UUID, body: GroupMembers, admin: AdminUser, db: DbSession
) -> list[UserOut]:
    try:
        rows = await identity.set_group_members(db, group_id, body.user_ids)
    except identity.IdentityError as exc:
        raise _http(exc) from exc
    return [UserOut.model_validate(row) for row in rows]
