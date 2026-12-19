"""Platform console: the tenants of this instance and their limits.

Every route here needs a platform admin, and the dependency sets the platform
database scope, so these queries read across tenants on purpose.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter

from app.api.deps import DbSession, PlatformUser
from app.schemas.tenants import (
    PurgeRequest,
    TenantAdminCreate,
    TenantCreate,
    TenantOut,
    TenantUpdate,
)
from app.services import tenants as tenant_service

router = APIRouter(prefix="/tenants")


@router.get("", response_model=list[TenantOut])
async def list_tenants(user: PlatformUser, db: DbSession) -> list[TenantOut]:
    return await tenant_service.list_tenants(db)


@router.post("", response_model=TenantOut, status_code=201)
async def create_tenant(body: TenantCreate, user: PlatformUser, db: DbSession) -> TenantOut:
    return await tenant_service.create_tenant(db, body, user.email)


@router.patch("/{tenant_id}", response_model=TenantOut)
async def update_tenant(
    tenant_id: uuid.UUID, body: TenantUpdate, user: PlatformUser, db: DbSession
) -> TenantOut:
    return await tenant_service.update_tenant(db, tenant_id, body, user.email)


@router.post("/{tenant_id}/admins", status_code=201)
async def create_tenant_admin(
    tenant_id: uuid.UUID, body: TenantAdminCreate, user: PlatformUser, db: DbSession
) -> dict:
    """Create an admin of a company, so it can sign in and add its people."""
    return await tenant_service.create_tenant_admin(db, tenant_id, body, user.email)


@router.post("/{tenant_id}/purge")
async def purge_tenant(
    tenant_id: uuid.UUID, body: PurgeRequest, user: PlatformUser, db: DbSession
) -> dict:
    """Remove one tenant, its files and its cached counters. Not reversible."""
    return await tenant_service.purge_tenant(db, tenant_id, body, user.email)
