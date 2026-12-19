from fastapi import APIRouter

from app.api.platform import health, tenants

router = APIRouter(prefix="/platform", tags=["platform"])
router.include_router(tenants.router)
router.include_router(health.router)
