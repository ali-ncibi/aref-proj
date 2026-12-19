"""Limits of one tenant.

Every limit is checked here, so one place decides. A null limit means the
tenant has no limit for that measure. The tenant comes from the request scope,
set by the API dependency or the worker job.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.data.models.agents import Agent
from app.data.models.identity import Tenant, User
from app.data.models.knowledge import Document, KnowledgeBase
from app.data.models.usage import UsageEvent
from app.data.tenant import current_tenant


class TenantLimitReached(Exception):
    """One limit of the tenant is full. Endpoints turn it into a 403."""

    def __init__(self, limit: str, message: str) -> None:
        super().__init__(message)
        self.limit = limit
        self.message = message


async def _tenant(db: AsyncSession) -> Tenant | None:
    tenant_id = current_tenant()
    if tenant_id is None:
        return None
    return await db.get(Tenant, tenant_id)


def _over(used: int, extra: int, limit: int) -> bool:
    return used + extra > limit


async def check_seats(db: AsyncSession) -> None:
    """Refuse a new user when the tenant has no free seat."""
    tenant = await _tenant(db)
    if tenant is None or tenant.limit_users is None:
        return
    active = await db.scalar(
        select(func.count(User.id)).where(User.is_active.is_(True), User.tenant_id == tenant.id)
    )
    if int(active or 0) >= tenant.limit_users:
        raise TenantLimitReached("limit_users", "This company reached its limit of users.")


async def check_storage(db: AsyncSession, extra_bytes: int) -> None:
    """Refuse a file that would take the tenant past its storage limit."""
    tenant = await _tenant(db)
    if tenant is None or tenant.limit_storage_bytes is None:
        return
    used = await db.scalar(
        select(func.coalesce(func.sum(Document.size_bytes), 0)).where(
            Document.tenant_id == tenant.id
        )
    )
    if _over(int(used or 0), max(0, extra_bytes), tenant.limit_storage_bytes):
        raise TenantLimitReached(
            "limit_storage",
            "This company reached its storage limit. Remove a file first.",
        )


async def check_agent_room(db: AsyncSession) -> None:
    """Refuse one more agent when the tenant has no room."""
    tenant = await _tenant(db)
    if tenant is None or tenant.limit_agents is None:
        return
    count = await db.scalar(
        select(func.count(Agent.id)).where(Agent.tenant_id == tenant.id, Agent.status != "archived")
    )
    if int(count or 0) >= tenant.limit_agents:
        raise TenantLimitReached("limit_agents", "This company reached its limit of agents.")


async def check_knowledge_base_room(db: AsyncSession) -> None:
    """Refuse one more knowledge base when the tenant has no room."""
    tenant = await _tenant(db)
    if tenant is None or tenant.limit_knowledge_bases is None:
        return
    count = await db.scalar(
        select(func.count(KnowledgeBase.id)).where(KnowledgeBase.tenant_id == tenant.id)
    )
    if int(count or 0) >= tenant.limit_knowledge_bases:
        raise TenantLimitReached(
            "limit_knowledge_bases",
            "This company reached its limit of knowledge bases.",
        )


async def check_usage(db: AsyncSession) -> None:
    """Refuse a message when the tenant used its daily or monthly allowance."""
    tenant = await _tenant(db)
    if tenant is None:
        return
    now = datetime.now(UTC)
    if tenant.limit_daily_messages is not None:
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        used = await db.scalar(
            select(func.count(UsageEvent.id)).where(
                UsageEvent.tenant_id == tenant.id,
                UsageEvent.created_at >= day_start,
                UsageEvent.completion_tokens > 0,
            )
        )
        if int(used or 0) >= tenant.limit_daily_messages:
            raise TenantLimitReached(
                "limit_daily_messages",
                "This company reached its daily message limit.",
            )
    if tenant.limit_monthly_tokens is not None:
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        total = await db.scalar(
            select(func.coalesce(func.sum(UsageEvent.total_tokens), 0)).where(
                UsageEvent.tenant_id == tenant.id,
                UsageEvent.created_at >= month_start,
            )
        )
        if int(total or 0) >= tenant.limit_monthly_tokens:
            raise TenantLimitReached(
                "limit_monthly_tokens",
                "This company reached its monthly token limit.",
            )
