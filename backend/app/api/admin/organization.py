"""The organization profile of the current workspace, sent to every agent."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import AdminUser, DbSession
from app.schemas.identity import OrganizationOut, OrganizationUpdate
from app.services import organization as organization_service

router = APIRouter(prefix="/organization")


@router.get("", response_model=OrganizationOut)
async def get_organization(admin: AdminUser, db: DbSession) -> OrganizationOut:
    return await organization_service.get_organization(db)


@router.patch("", response_model=OrganizationOut)
async def update_organization(
    body: OrganizationUpdate, admin: AdminUser, db: DbSession
) -> OrganizationOut:
    """Change the name or the description. A field left out keeps its stored value."""
    return await organization_service.update_organization(db, body, admin.email)
