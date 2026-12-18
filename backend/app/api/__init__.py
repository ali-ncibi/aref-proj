from fastapi import APIRouter

from app.api import agents, auth, connectors, conversations, documents, usage
from app.api.admin import router as admin_router
from app.api.platform import router as platform_router
from app.api.public import router as public_router
from app.core.config import settings
from app.schemas import HealthOut

router = APIRouter(prefix="/api")
router.include_router(auth.router)
router.include_router(agents.router)
router.include_router(conversations.router)
router.include_router(documents.router)
router.include_router(usage.router)
router.include_router(connectors.router)
router.include_router(admin_router)
router.include_router(platform_router)
router.include_router(public_router)


@router.get("/health", response_model=HealthOut, tags=["ops"])


async def health() -> HealthOut:
    return HealthOut(status="ok", version=settings.app_version)
