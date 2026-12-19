"""Organization profile use cases for agents and the admin page."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import DomainError
from app.core.organization_text import organization_block
from app.data.models.identity import Tenant
from app.data.tenant import current_tenant
from app.schemas.identity import OrganizationOut, OrganizationUpdate
from app.services.audit import record


class OrganizationError(DomainError):
    """An organization profile change is not valid."""

    statuses = {"not_found": 404}


async def organization_for(db: AsyncSession) -> str:
    """The organization profile of the current tenant, read on the caller's session."""
    tenant_id = current_tenant()
    if tenant_id is None:
        return ""
    tenant = await db.get(Tenant, tenant_id)
    if tenant is None:
        return ""
    return organization_block(tenant.name, tenant.description)


def _out(tenant: Tenant) -> OrganizationOut:
    return OrganizationOut(
        name=tenant.name,
        description=tenant.description,
        agent_context=organization_block(tenant.name, tenant.description),
    )


async def _tenant_or_error(db: AsyncSession) -> Tenant:
    tenant = await db.get(Tenant, current_tenant())
    if tenant is None:
        raise OrganizationError("not_found", "Organization not found.")
    return tenant


async def get_organization(db: AsyncSession) -> OrganizationOut:
    return _out(await _tenant_or_error(db))


async def update_organization(
    db: AsyncSession, body: OrganizationUpdate, actor_email: str
) -> OrganizationOut:
    """Change the name or the description. A field left out keeps its stored value."""
    tenant = await _tenant_or_error(db)
    name = tenant.name
    if body.name is not None:
        name = body.name.strip()
        if not name:
            raise OrganizationError("name_required", "Organization name is required.")
    description = tenant.description
    if body.description is not None:
        description = body.description.strip()
    changes: list[str] = []
    if name != tenant.name:
        changes.append("name changed")
    if description != tenant.description:
        changes.append("description changed")
    if not changes:
        return _out(tenant)
    tenant.name = name
    tenant.description = description
    await record(db, actor_email, "organization.updated", name, "; ".join(changes))
    await db.commit()
    await db.refresh(tenant)
    return _out(tenant)


__all__ = [
    "OrganizationError",
    "get_organization",
    "organization_block",
    "organization_for",
    "update_organization",
]
