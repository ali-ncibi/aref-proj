"""Grant administration use cases for one tenant."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import DomainError
from app.data.models.agents import Agent
from app.data.models.grants import Grant
from app.data.models.identity import Group, User


class GrantAdminError(DomainError):
    """A grant request cannot be completed."""

    statuses = {"not_found": 404, "grant_exists": 409}


async def _grant_or_404(db: AsyncSession, grant_id: uuid.UUID) -> Grant:
    grant = await db.get(Grant, grant_id)
    if grant is None:
        raise GrantAdminError("not_found", "Grant not found.")
    return grant


async def list_grants(db: AsyncSession, agent_id: uuid.UUID | None = None) -> list[Grant]:
    stmt = select(Grant).order_by(Grant.created_at.desc())
    if agent_id is not None:
        stmt = stmt.where(Grant.agent_id == agent_id)
    return list((await db.scalars(stmt)).all())


async def create_grant(
    db: AsyncSession,
    *,
    actor_id: uuid.UUID,
    agent_id: uuid.UUID,
    subject_type: str,
    user_id: uuid.UUID | None,
    group_id: uuid.UUID | None,
    daily_message_limit: int | None,
    monthly_token_limit: int | None,
    expires_at,
) -> Grant:
    if await db.get(Agent, agent_id) is None:
        raise GrantAdminError("not_found", "Agent not found.")
    if subject_type == "user" and user_id is None:
        raise GrantAdminError("missing_subject", "Choose a user for this grant.")
    if subject_type == "group" and group_id is None:
        raise GrantAdminError("missing_subject", "Choose a group for this grant.")
    if user_id is not None and await db.get(User, user_id) is None:
        raise GrantAdminError("not_found", "User not found.")
    if group_id is not None and await db.get(Group, group_id) is None:
        raise GrantAdminError("not_found", "Group not found.")

    subject_clause = (
        Grant.user_id == user_id if subject_type == "user" else Grant.group_id == group_id
    )
    existing = await db.scalar(
        select(Grant.id).where(
            Grant.agent_id == agent_id,
            Grant.subject_type == subject_type,
            subject_clause,
        )
    )
    if existing is not None:
        raise GrantAdminError(
            "grant_exists",
            f"This {subject_type} already has a grant for this agent. "
            "Edit the existing grant instead.",
        )

    grant = Grant(
        subject_type=subject_type,
        user_id=user_id,
        group_id=group_id,
        agent_id=agent_id,
        daily_message_limit=daily_message_limit,
        monthly_token_limit=monthly_token_limit,
        expires_at=expires_at,
        created_by=actor_id,
    )
    db.add(grant)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise GrantAdminError(
            "grant_exists",
            "This subject already has a grant for this agent.",
        ) from exc
    await db.refresh(grant)
    return grant


async def update_grant(
    db: AsyncSession,
    grant_id: uuid.UUID,
    *,
    fields: set[str],
    daily_message_limit: int | None,
    monthly_token_limit: int | None,
    expires_at,
) -> Grant:
    grant = await _grant_or_404(db, grant_id)
    if "daily_message_limit" in fields:
        grant.daily_message_limit = daily_message_limit
    if "monthly_token_limit" in fields:
        grant.monthly_token_limit = monthly_token_limit
    if "expires_at" in fields:
        grant.expires_at = expires_at
    await db.commit()
    await db.refresh(grant)
    return grant


async def delete_grant(db: AsyncSession, grant_id: uuid.UUID) -> None:
    grant = await _grant_or_404(db, grant_id)
    await db.delete(grant)
    await db.commit()
