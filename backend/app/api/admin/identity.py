from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select

from app.agents.graph import delete_threads
from app.core.rbac import AdminUser, DbSession
from app.core.security import hash_password
from app.core.tenant import current_tenant
from app.db.models import Conversation, Group, GroupMember, User
from app.schemas import GroupCreate, GroupMembers, GroupOut, UserCreate, UserOut, UserUpdate
from app.services.tenant_limits import TenantLimitReached, check_seats

router = APIRouter()


async def _user_or_404(db, user_id: uuid.UUID) -> User:
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "User not found."},
        )
    return user


@router.get("/users", response_model=list[UserOut])
async def list_users(admin: AdminUser, db: DbSession) -> list[UserOut]:
    rows = (await db.scalars(select(User).order_by(User.email))).all()
    return [UserOut.model_validate(row) for row in rows]


@router.post("/users", response_model=UserOut, status_code=201)
async def create_user(body: UserCreate, admin: AdminUser, db: DbSession) -> UserOut:
    try:
        await check_seats(db)
    except TenantLimitReached as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "limit_reached", "message": exc.message},
        ) from exc
    existing = await db.scalar(select(User).where(func.lower(User.email) == body.email.lower()))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "duplicate_email", "message": "This email is already in use."},
        )
    user = User(
        tenant_id=current_tenant(),
        email=body.email.lower(),
        name=body.name or body.email,
        role=body.role,
        password_hash=hash_password(body.password) if body.password else None,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return UserOut.model_validate(user)


@router.patch("/users/{user_id}", response_model=UserOut)
async def update_user(
    user_id: uuid.UUID, body: UserUpdate, admin: AdminUser, db: DbSession
) -> UserOut:
    user = await _user_or_404(db, user_id)
    if body.name is not None:
        user.name = body.name
    if body.role is not None:
        user.role = body.role
    if body.is_active is not None:
        if body.is_active is False and user.id == admin.id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"code": "self_ban", "message": "You cannot ban your own account."},
            )
        user.is_active = body.is_active
    if body.password:
        user.password_hash = hash_password(body.password)
    await db.commit()
    await db.refresh(user)
    return UserOut.model_validate(user)


@router.delete("/users/{user_id}", status_code=204)
async def delete_user(user_id: uuid.UUID, admin: AdminUser, db: DbSession) -> None:
    user = await _user_or_404(db, user_id)
    if user.id == admin.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "self_delete", "message": "You cannot delete your own account."},
        )
    conversation_ids = list(
        await db.scalars(select(Conversation.id).where(Conversation.user_id == user.id))
    )
    await db.delete(user)
    await db.commit()
    await delete_threads(conversation_ids)


@router.get("/groups", response_model=list[GroupOut])
async def list_groups(admin: AdminUser, db: DbSession) -> list[GroupOut]:
    rows = (await db.scalars(select(Group).order_by(Group.name))).all()
    return [GroupOut.model_validate(row) for row in rows]


@router.post("/groups", response_model=GroupOut, status_code=201)
async def create_group(body: GroupCreate, admin: AdminUser, db: DbSession) -> GroupOut:
    group = Group(name=body.name, description=body.description)
    db.add(group)
    await db.commit()
    await db.refresh(group)
    return GroupOut.model_validate(group)


@router.patch("/groups/{group_id}", response_model=GroupOut)
async def update_group(
    group_id: uuid.UUID, body: GroupCreate, admin: AdminUser, db: DbSession
) -> GroupOut:
    group = await db.get(Group, group_id)
    if group is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Group not found."},
        )
    group.name = body.name
    group.description = body.description
    await db.commit()
    await db.refresh(group)
    return GroupOut.model_validate(group)


@router.delete("/groups/{group_id}", status_code=204)
async def delete_group(group_id: uuid.UUID, admin: AdminUser, db: DbSession) -> None:
    group = await db.get(Group, group_id)
    if group is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Group not found."},
        )
    await db.delete(group)
    await db.commit()


@router.get("/groups/{group_id}/members", response_model=list[UserOut])
async def group_members(group_id: uuid.UUID, admin: AdminUser, db: DbSession) -> list[UserOut]:
    rows = (
        await db.scalars(
            select(User)
            .join(GroupMember, GroupMember.user_id == User.id)
            .where(GroupMember.group_id == group_id)
            .order_by(User.email)
        )
    ).all()
    return [UserOut.model_validate(row) for row in rows]


@router.put("/groups/{group_id}/members", response_model=list[UserOut])
async def set_group_members(
    group_id: uuid.UUID, body: GroupMembers, admin: AdminUser, db: DbSession
) -> list[UserOut]:
    group = await db.get(Group, group_id)
    if group is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Group not found."},
        )
    existing = (await db.scalars(select(GroupMember).where(GroupMember.group_id == group_id))).all()
    for row in existing:
        await db.delete(row)
    for user_id in set(body.user_ids):
        db.add(GroupMember(group_id=group_id, user_id=user_id))
    await db.commit()
    return await group_members(group_id, admin, db)
