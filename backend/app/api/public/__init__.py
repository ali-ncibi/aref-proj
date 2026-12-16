from fastapi import APIRouter

from app.api.public import chat

router = APIRouter()
router.include_router(chat.router)
