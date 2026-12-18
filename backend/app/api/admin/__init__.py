from fastapi import APIRouter

from app.api.admin import (
    agents,
    api_keys,
    audit,
    connectors,
    conversations,
    evaluations,
    grants,
    health,
    identity,
    knowledge,
    organization,
    providers,
    tools,
    usage,
)

router = APIRouter(prefix="/admin", tags=["admin"])
router.include_router(agents.router)
router.include_router(api_keys.router)
router.include_router(conversations.router)
router.include_router(audit.router)
router.include_router(knowledge.router)
router.include_router(identity.router)
router.include_router(organization.router)
router.include_router(grants.router)
router.include_router(providers.router)
router.include_router(usage.router)
router.include_router(tools.router)
router.include_router(connectors.router)
router.include_router(evaluations.router)
router.include_router(health.router)
