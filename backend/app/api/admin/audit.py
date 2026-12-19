from __future__ import annotations

from datetime import date

from fastapi import APIRouter

from app.api.deps import AdminUser, DbSession
from app.core.config import settings
from app.schemas.audit import AuditEventOut, AuditEventPage
from app.schemas.chat import ConversationViewFilters, ConversationViewOut, ConversationViewPage
from app.services import audit as audit_service

router = APIRouter(prefix="/audit")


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
    page = await audit_service.list_conversation_views(
        db,
        admin_email=admin_email,
        agent_name=agent_name,
        since=since,
        until=until,
        limit=limit,
        offset=offset,
    )
    return ConversationViewPage(
        items=[ConversationViewOut.model_validate(row) for row in page.rows],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )


@router.get("/actions", response_model=AuditEventPage)
async def list_audit_events(
    admin: AdminUser, db: DbSession, limit: int = settings.page_size, offset: int = 0
) -> AuditEventPage:
    page = await audit_service.list_audit_events(db, limit=limit, offset=offset)
    return AuditEventPage(
        items=[AuditEventOut.model_validate(row) for row in page.rows],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )


@router.get("/conversation-views/filters", response_model=ConversationViewFilters)
async def list_conversation_view_filters(
    admin: AdminUser, db: DbSession
) -> ConversationViewFilters:
    filters = await audit_service.conversation_view_filters(db)
    return ConversationViewFilters(admins=filters.admins, agents=filters.agents)
