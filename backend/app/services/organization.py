"""Organization profile for agents and the admin preview."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.organization_text import organization_block
from app.core.tenant import current_tenant
from app.db.models import Tenant


async def organization_for(db: AsyncSession) -> str:
    """The organization profile of the current tenant, read on the caller's session."""
    tenant_id = current_tenant()
    if tenant_id is None:
        return ""
    tenant = await db.get(Tenant, tenant_id)
    if tenant is None:
        return ""
    return organization_block(tenant.name, tenant.description)


__all__ = ["organization_block", "organization_for"]
