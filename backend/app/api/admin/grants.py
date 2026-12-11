from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.rbac import AdminUser, DbSession
from app.db.models import Agent, Grant, Group, User
from app.schemas import GrantCreate, GrantOut, GrantUpdate

router = APIRouter()


@router.get("/grants", response_model=list[GrantOut])
async def list_grants(
    admin: AdminUser, db: DbSession, agent_id: uuid.UUID | None = None
) -> list[GrantOut]:
    stmt = select(Grant).order_by(Grant.created_at.desc())
    if agent_id is not None:
        stmt = stmt.where(Grant.agent_id == agent_id)
    rows = (await db.scalars(stmt)).all()
    return [GrantOut.model_validate(row) for row in rows]


@router.post("/grants", response_model=GrantOut, status_code=201)
async def create_grant(body: GrantCreate, admin: AdminUser, db: DbSession) -> GrantOut:
    if await db.get(Agent, body.agent_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Agent not found."},
        )
    if body.subject_type == "user" and body.user_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "missing_subject", "message": "Choose a user for this grant."},
        )
    if body.subject_type == "group" and body.group_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "missing_subject", "message": "Choose a group for this grant."},
        )
    if body.user_id is not None and await db.get(User, body.user_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "User not found."},
        )
    if body.group_id is not None and await db.get(Group, body.group_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Group not found."},
        )

    subject_clause = (
        Grant.user_id == body.user_id
        if body.subject_type == "user"
        else Grant.group_id == body.group_id
    )
    existing = await db.scalar(
        select(Grant.id).where(
            Grant.agent_id == body.agent_id,
            Grant.subject_type == body.subject_type,
            subject_clause,
        )
    )
    if existing is not None:
        subject = "user" if body.subject_type == "user" else "group"
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "grant_exists",
                "message": (
                    f"This {subject} already has a grant for this agent. "
                    "Edit the existing grant instead."
                ),
            },
        )

    grant = Grant(
        subject_type=body.subject_type,
        user_id=body.user_id,
        group_id=body.group_id,
        agent_id=body.agent_id,
        daily_message_limit=body.daily_message_limit,
        monthly_token_limit=body.monthly_token_limit,
        expires_at=body.expires_at,
        created_by=admin.id,
    )
    db.add(grant)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "grant_exists",
                "message": "This subject already has a grant for this agent.",
            },
        ) from exc
    await db.refresh(grant)
    return GrantOut.model_validate(grant)


@router.patch("/grants/{grant_id}", response_model=GrantOut)
async def update_grant(
    grant_id: uuid.UUID, body: GrantUpdate, admin: AdminUser, db: DbSession
) -> GrantOut:
    grant = await db.get(Grant, grant_id)
    if grant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Grant not found."},
        )
    sent = body.model_fields_set
    if "daily_message_limit" in sent:
        grant.daily_message_limit = body.daily_message_limit
    if "monthly_token_limit" in sent:
        grant.monthly_token_limit = body.monthly_token_limit
    if "expires_at" in sent:
        grant.expires_at = body.expires_at
    await db.commit()
    await db.refresh(grant)
    return GrantOut.model_validate(grant)


@router.delete("/grants/{grant_id}", status_code=204)
async def delete_grant(grant_id: uuid.UUID, admin: AdminUser, db: DbSession) -> None:
    grant = await db.get(Grant, grant_id)
    if grant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Grant not found."},
        )
    await db.delete(grant)
    await db.commit()
