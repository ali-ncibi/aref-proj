"""Operational endpoints: the unauthenticated liveness probe."""

from __future__ import annotations

from fastapi import APIRouter

from app.core.config import settings
from app.schemas.ops import HealthOut

router = APIRouter(tags=["ops"])


@router.get("/health", response_model=HealthOut)
async def health() -> HealthOut:
    return HealthOut(status="ok", version=settings.app_version)
