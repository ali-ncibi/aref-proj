"""The service checks, for the platform console only."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import DbSession, PlatformUser
from app.services.health import HealthReport, system_health

router = APIRouter(prefix="/health")


@router.get("", response_model=HealthReport)
async def platform_health(user: PlatformUser, db: DbSession) -> HealthReport:
    """The service checks, for the platform console only."""
    return await system_health(db)
