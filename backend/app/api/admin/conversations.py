from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, HTTPException, status

from app.api.errors import to_http
from app.core.config import settings
from app.core.rbac import AdminUser, DbSession
from app.schemas import (
    AdminConversationDetail,
    AdminConversationOut,
    AdminConversationPage,
    ChatMessageOut,
)
from app.services import conversation_admin as service
from app.services.conversation_admin import ConversationAdminError

router = APIRouter()


def _not_found(exc: ConversationAdminError) -> HTTPException:
    return to_http(
        exc,
        {"not_found": status.HTTP_404_NOT_FOUND},
        default=status.HTTP_404_NOT_FOUND,
    )


@router.get("/conversations", response_model=AdminConversationPage)
async def list_conversations(
    admin: AdminUser,
    db: DbSession,
    agent_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    since: date | None = None,
    until: date | None = None,
    limit: int = settings.page_size,
    offset: int = 0,
) -> AdminConversationPage:
    page = await service.list_admin_conversations(
        db,
        agent_id=agent_id,
        user_id=user_id,
        since=since,
        until=until,
        limit=limit,
        offset=offset,
    )
    return AdminConversationPage(
        items=[
            AdminConversationOut(
                id=item.conversation.id,
                title=item.conversation.title,
                agent_id=item.conversation.agent_id,
                agent_name=item.agent_name,
                user_id=item.conversation.user_id,
                user_name=item.user_name,
                user_email=item.user_email,
                api_key_name=item.api_key_name,
                created_at=item.conversation.created_at,
                updated_at=item.conversation.updated_at,
            )
            for item in page.items
        ],
        total=page.total,
        total_including_private=page.total_including_private,
        total_with_messages=page.total_with_messages,
        limit=page.limit,
        offset=page.offset,
    )


@router.get("/conversations/{conversation_id}", response_model=AdminConversationDetail)
async def get_conversation(
    conversation_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> AdminConversationDetail:
    try:
        data = await service.get_admin_conversation_detail(
            db,
            conversation_id,
            admin_id=admin.id,
            admin_email=admin.email,
        )
    except ConversationAdminError as exc:
        raise _not_found(exc) from exc
    conversation = data.conversation
    return AdminConversationDetail(
        id=conversation.id,
        title=conversation.title,
        agent_id=conversation.agent_id,
        agent_name=data.agent_name,
        user_id=conversation.user_id,
        user_name=data.user_name,
        user_email=data.user_email,
        api_key_name=data.api_key_name,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        messages=[ChatMessageOut.model_validate(row) for row in data.messages],
    )
