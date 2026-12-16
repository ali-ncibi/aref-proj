from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenant import current_tenant
from app.db.models import AuditEvent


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
