"""Root API router: assembles the audience routers under /api."""

from fastapi import APIRouter

from app.api.admin import router as admin_router
from app.api.agents import router as agents_router
from app.api.auth import router as auth_router
from app.api.connectors_oauth import router as connectors_oauth_router
from app.api.conversations import router as conversations_router
from app.api.documents import router as documents_router
from app.api.ops import router as ops_router
from app.api.platform import router as platform_router
from app.api.public import router as public_router
from app.api.usage import router as usage_router

router = APIRouter(prefix="/api")
router.include_router(auth_router)
router.include_router(agents_router)
router.include_router(conversations_router)
router.include_router(documents_router)
router.include_router(usage_router)
router.include_router(connectors_oauth_router)
router.include_router(admin_router)
router.include_router(platform_router)
router.include_router(public_router)
router.include_router(ops_router)
