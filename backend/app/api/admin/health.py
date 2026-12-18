"""A small health view for the API, Postgres, Redis and the worker."""

from __future__ import annotations

from fastapi import APIRouter

from app.core.rbac import DbSession, StaffUser
from app.schemas import AdminHealthOut
from app.services.health import system_health

router = APIRouter()


@router.get("/health", response_model=AdminHealthOut)
async def health(admin: StaffUser, db: DbSession) -> AdminHealthOut:
    return await system_health(db)
