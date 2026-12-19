from fastapi import APIRouter

from app.api.public import chat

router = APIRouter(prefix="/public", tags=["public"])
router.include_router(chat.router)
