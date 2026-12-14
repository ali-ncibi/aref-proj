from __future__ import annotations

from datetime import UTC, date, datetime, time

from fastapi import APIRouter
from sqlalchemy import func, select

from app.core.config import settings
from app.core.rbac import AdminUser, DbSession
from app.db.models import AuditEvent, ConversationView
from app.schemas import (
    AuditEventOut,
    AuditEventPage,
    ConversationViewFilters,
    ConversationViewOut,
    ConversationViewPage,
)

router = APIRouter()


@router.get("/conversation-views", response_model=ConversationViewPage)
async def list_conversation_views(
    admin: AdminUser,
    db: DbSession,
    admin_email: str | None = None,
    agent_name: str | None = None,
    since: date | None = None,
    until: date | None = None,
    limit: int = settings.page_size,
    offset: int = 0,
) -> ConversationViewPage:
    conditions = []
    if admin_email:
        conditions.append(ConversationView.admin_email == admin_email)
    if agent_name:
        conditions.append(ConversationView.agent_name == agent_name)
    if since is not None:
        conditions.append(
            ConversationView.viewed_at
            >= datetime.combine(since, time.min, tzinfo=UTC)
        )
    if until is not None:
        conditions.append(
            ConversationView.viewed_at
            <= datetime.combine(until, time.max, tzinfo=UTC)
        )

    limit = min(max(limit, 1), settings.page_size)
    offset = max(offset, 0)
    total = (
        await db.scalar(
            select(func.count()).select_from(ConversationView).where(*conditions)
        )
    ) or 0
    rows = (
        await db.scalars(
            select(ConversationView)
            .where(*conditions)
            .order_by(ConversationView.viewed_at.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return ConversationViewPage(
        items=[ConversationViewOut.model_validate(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/audit/actions", response_model=AuditEventPage)
async def list_audit_events(
    admin: AdminUser, db: DbSession, limit: int = settings.page_size, offset: int = 0
) -> AuditEventPage:
    limit = min(max(limit, 1), settings.page_size)
    offset = max(offset, 0)
    total = (
        await db.scalar(select(func.count()).select_from(AuditEvent))
    ) or 0
    rows = (
        await db.scalars(
            select(AuditEvent)
            .order_by(AuditEvent.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return AuditEventPage(
        items=[AuditEventOut.model_validate(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/conversation-views/filters", response_model=ConversationViewFilters)
async def list_conversation_view_filters(
    admin: AdminUser, db: DbSession
) -> ConversationViewFilters:
    admins = (
        await db.scalars(
            select(ConversationView.admin_email)
            .distinct()
            .where(ConversationView.admin_email != "")
            .order_by(ConversationView.admin_email)
        )
    ).all()
    agents = (
        await db.scalars(
            select(ConversationView.agent_name)
            .distinct()
            .where(ConversationView.agent_name != "")
            .order_by(ConversationView.agent_name)
        )
    ).all()
    return ConversationViewFilters(admins=list(admins), agents=list(agents))
