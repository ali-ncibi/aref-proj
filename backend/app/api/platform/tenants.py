"""Platform console: the tenants of this instance and their limits.

Every route here needs a platform admin, and the dependency sets the platform
database scope, so these queries read across tenants on purpose.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException

from app.api.errors import to_http
from app.core.rbac import DbSession, PlatformUser
from app.services import tenants as tenant_service
from app.services.health import HealthReport, system_health
from app.services.tenant_schemas import (
    PurgeRequest,
    TenantAdminCreate,
    TenantCreate,
    TenantOut,
    TenantUpdate,
)

router = APIRouter(prefix="/platform", tags=["platform"])

_TENANT_STATUS = {
    "not_found": 404,
    "slug_taken": 409,
    "domain_taken": 409,
    "duplicate_email": 409,
}


def _http_error(exc: tenant_service.TenantAdminError) -> HTTPException:
    return to_http(exc, _TENANT_STATUS)


@router.get("/tenants", response_model=list[TenantOut])
async def list_tenants(user: PlatformUser, db: DbSession) -> list[TenantOut]:
    return await tenant_service.list_tenants(db)


@router.post("/tenants", response_model=TenantOut, status_code=201)
async def create_tenant(body: TenantCreate, user: PlatformUser, db: DbSession) -> TenantOut:
    try:
        return await tenant_service.create_tenant(db, body, user.email)
    except tenant_service.TenantAdminError as exc:
        raise _http_error(exc) from exc


@router.patch("/tenants/{tenant_id}", response_model=TenantOut)
async def update_tenant(
    tenant_id: uuid.UUID, body: TenantUpdate, user: PlatformUser, db: DbSession
) -> TenantOut:
    try:
        return await tenant_service.update_tenant(db, tenant_id, body, user.email)
    except tenant_service.TenantAdminError as exc:
        raise _http_error(exc) from exc


@router.post("/tenants/{tenant_id}/admins", status_code=201)
async def create_tenant_admin(
    tenant_id: uuid.UUID, body: TenantAdminCreate, user: PlatformUser, db: DbSession
) -> dict:
    """Create an admin of a company, so it can sign in and add its people."""
    try:
        return await tenant_service.create_tenant_admin(db, tenant_id, body, user.email)
    except tenant_service.TenantAdminError as exc:
        raise _http_error(exc) from exc


@router.post("/tenants/{tenant_id}/purge")
async def purge_tenant(
    tenant_id: uuid.UUID, body: PurgeRequest, user: PlatformUser, db: DbSession
) -> dict:
    """Remove one tenant, its files and its cached counters. Not reversible."""
    try:
        return await tenant_service.purge_tenant(db, tenant_id, body, user.email)
    except tenant_service.TenantAdminError as exc:
        raise _http_error(exc) from exc


@router.get("/health", response_model=HealthReport)
async def platform_health(user: PlatformUser, db: DbSession) -> HealthReport:
    """The service checks, for the platform console only."""
    return await system_health(db)
