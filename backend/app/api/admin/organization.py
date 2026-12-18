"""The organization profile of the current workspace, sent to every agent."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from app.core.rbac import AdminUser, DbSession
from app.core.tenant import current_tenant
from app.db.models import Tenant
from app.schemas import OrganizationOut, OrganizationUpdate
from app.services.audit import record
from app.services.organization import organization_block

router = APIRouter()


async def _tenant_or_404(db) -> Tenant:
    tenant = await db.get(Tenant, current_tenant())
    if tenant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Organization not found."},
        )
    return tenant


def _out(tenant: Tenant) -> OrganizationOut:
    return OrganizationOut(
        name=tenant.name,
        description=tenant.description,
        agent_context=organization_block(tenant.name, tenant.description),
    )


@router.get("/organization", response_model=OrganizationOut)
async def get_organization(admin: AdminUser, db: DbSession) -> OrganizationOut:
    return _out(await _tenant_or_404(db))


@router.patch("/organization", response_model=OrganizationOut)
async def update_organization(
    body: OrganizationUpdate, admin: AdminUser, db: DbSession
) -> OrganizationOut:
    """Change the name or the description. A field left out keeps its stored value."""
    tenant = await _tenant_or_404(db)
    name = tenant.name
    if body.name is not None:
        name = body.name.strip()
        if not name:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"code": "name_required", "message": "Organization name is required."},
            )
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
    await record(db, admin.email, "organization.updated", name, "; ".join(changes))
    await db.commit()
    await db.refresh(tenant)
    return _out(tenant)
