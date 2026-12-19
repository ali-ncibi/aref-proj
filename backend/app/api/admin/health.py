"""A small health view for the API, Postgres, Redis and the worker."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import DbSession, StaffUser
from app.services.health import HealthReport, system_health

router = APIRouter(prefix="/health")


@router.get("", response_model=HealthReport)
async def health(admin: StaffUser, db: DbSession) -> HealthReport:
    return await system_health(db)
