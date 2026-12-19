"""User, group and membership use cases for one tenant."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import DomainError
from app.core.security import hash_password
from app.data.models.conversations import Conversation
from app.data.models.identity import Group, GroupMember, User
from app.data.tenant import current_tenant
from app.services.tenant_limits import TenantLimitReached, check_seats
from app.services.threads import clear_threads


class IdentityError(DomainError):
    """A user or group request cannot be completed."""

    statuses = {"not_found": 404, "limit_reached": 403, "duplicate_email": 409}


async def _user_or_404(db: AsyncSession, user_id: uuid.UUID) -> User:
    user = await db.get(User, user_id)
    if user is None:
        raise IdentityError("not_found", "User not found.")
    return user


async def _group_or_404(db: AsyncSession, group_id: uuid.UUID) -> Group:
    group = await db.get(Group, group_id)
    if group is None:
        raise IdentityError("not_found", "Group not found.")
    return group


async def list_users(db: AsyncSession) -> list[User]:
    return list((await db.scalars(select(User).order_by(User.email))).all())


async def create_user(
    db: AsyncSession, *, email: str, name: str, role: str, password: str | None
) -> User:
    try:
        await check_seats(db)
    except TenantLimitReached as exc:
        raise IdentityError("limit_reached", exc.message) from exc
    clean_email = email.lower()
    existing = await db.scalar(select(User).where(func.lower(User.email) == clean_email))
    if existing is not None:
        raise IdentityError("duplicate_email", "This email is already in use.")
    user = User(
        tenant_id=current_tenant(),
        email=clean_email,
        name=name or email,
        role=role,
        password_hash=hash_password(password) if password else None,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


async def update_user(
    db: AsyncSession,
    *,
    actor: User,
    user_id: uuid.UUID,
    name: str | None,
    role: str | None,
    is_active: bool | None,
    password: str | None,
) -> User:
    user = await _user_or_404(db, user_id)
    if name is not None:
        user.name = name
    if role is not None:
        user.role = role
    if is_active is not None:
        if is_active is False and user.id == actor.id:
            raise IdentityError("self_ban", "You cannot ban your own account.")
        user.is_active = is_active
    if password:
        user.password_hash = hash_password(password)
    await db.commit()
    await db.refresh(user)
    return user


async def delete_user(db: AsyncSession, *, actor: User, user_id: uuid.UUID) -> None:
    user = await _user_or_404(db, user_id)
    if user.id == actor.id:
        raise IdentityError("self_delete", "You cannot delete your own account.")
    conversation_ids = list(
        await db.scalars(select(Conversation.id).where(Conversation.user_id == user.id))
    )
    await db.delete(user)
    await db.commit()
    await clear_threads(conversation_ids)


async def list_groups(db: AsyncSession) -> list[Group]:
    return list((await db.scalars(select(Group).order_by(Group.name))).all())


async def create_group(db: AsyncSession, *, name: str, description: str) -> Group:
    group = Group(name=name, description=description)
    db.add(group)
    await db.commit()
    await db.refresh(group)
    return group


async def update_group(
    db: AsyncSession, group_id: uuid.UUID, *, name: str, description: str
) -> Group:
    group = await _group_or_404(db, group_id)
    group.name = name
    group.description = description
    await db.commit()
    await db.refresh(group)
    return group


async def delete_group(db: AsyncSession, group_id: uuid.UUID) -> None:
    group = await _group_or_404(db, group_id)
    await db.delete(group)
    await db.commit()


async def group_members(db: AsyncSession, group_id: uuid.UUID) -> list[User]:
    rows = await db.scalars(
        select(User)
        .join(GroupMember, GroupMember.user_id == User.id)
        .where(GroupMember.group_id == group_id)
        .order_by(User.email)
    )
    return list(rows.all())


async def set_group_members(
    db: AsyncSession, group_id: uuid.UUID, user_ids: list[uuid.UUID]
) -> list[User]:
    await _group_or_404(db, group_id)
    existing = (await db.scalars(select(GroupMember).where(GroupMember.group_id == group_id))).all()
    for row in existing:
        await db.delete(row)
    for user_id in set(user_ids):
        db.add(GroupMember(group_id=group_id, user_id=user_id))
    await db.commit()
    return await group_members(db, group_id)
