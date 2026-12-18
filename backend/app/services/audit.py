"""Audit log records and admin audit query use cases."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.data.models import AuditEvent, ConversationView
from app.data.tenant import current_tenant


@dataclass
class ConversationViewPageData:
    rows: list[ConversationView]
    total: int
    limit: int
    offset: int


@dataclass
class AuditEventPageData:
    rows: list[AuditEvent]
    total: int
    limit: int
    offset: int


@dataclass
class ConversationViewFiltersData:
    admins: list[str]
    agents: list[str]


async def record(
    db: AsyncSession, actor_email: str, action: str, target: str = "", detail: str = ""
) -> AuditEvent:
    """Add one admin action to the log. The caller commits."""
    event = AuditEvent(
        tenant_id=current_tenant(),
        actor_email=actor_email,
        action=action,
        target=target[:300],
        detail=detail[:2000],
    )
    db.add(event)
    return event


async def list_conversation_views(
    db: AsyncSession,
    *,
    admin_email: str | None = None,
    agent_name: str | None = None,
    since: date | None = None,
    until: date | None = None,
    limit: int = settings.page_size,
    offset: int = 0,
) -> ConversationViewPageData:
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
    rows = list(
        (
            await db.scalars(
                select(ConversationView)
                .where(*conditions)
                .order_by(ConversationView.viewed_at.desc())
                .limit(limit)
                .offset(offset)
            )
        ).all()
    )
    return ConversationViewPageData(
        rows=rows, total=total, limit=limit, offset=offset
    )


async def list_audit_events(
    db: AsyncSession,
    *,
    limit: int = settings.page_size,
    offset: int = 0,
) -> AuditEventPageData:
    limit = min(max(limit, 1), settings.page_size)
    offset = max(offset, 0)
    total = (
        await db.scalar(select(func.count()).select_from(AuditEvent))
    ) or 0
    rows = list(
        (
            await db.scalars(
                select(AuditEvent)
                .order_by(AuditEvent.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
        ).all()
    )
    return AuditEventPageData(
        rows=rows, total=total, limit=limit, offset=offset
    )


async def conversation_view_filters(db: AsyncSession) -> ConversationViewFiltersData:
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
    return ConversationViewFiltersData(admins=list(admins), agents=list(agents))
