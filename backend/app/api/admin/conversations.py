from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, time

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select

from app.core.config import settings
from app.core.rbac import AdminUser, DbSession
from app.db.models import Agent, ApiKey, Conversation, ConversationView, Message, User
from app.schemas import (
    AdminConversationDetail,
    AdminConversationOut,
    AdminConversationPage,
    ChatMessageOut,
)

router = APIRouter()


async def _visible(
    db, conversation_id: uuid.UUID
) -> tuple[Conversation, Agent, User | None, ApiKey | None]:
    """Load a conversation and the rows its viewer needs, or fail as not found."""
    conversation = await db.get(Conversation, conversation_id)
    agent = await db.get(Agent, conversation.agent_id) if conversation else None
    user = (
        await db.get(User, conversation.user_id)
        if conversation is not None and conversation.user_id is not None
        else None
    )
    key = (
        await db.get(ApiKey, conversation.api_key_id)
        if conversation is not None and conversation.api_key_id is not None
        else None
    )
    if conversation is None or agent is None or agent.private_conversations:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Conversation not found."},
        )
    return conversation, agent, user, key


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
    conditions = []
    if agent_id is not None:
        conditions.append(Conversation.agent_id == agent_id)
    if user_id is not None:
        conditions.append(Conversation.user_id == user_id)
    if since is not None:
        conditions.append(
            Conversation.created_at >= datetime.combine(since, time.min, tzinfo=UTC)
        )
    if until is not None:
        conditions.append(
            Conversation.created_at <= datetime.combine(until, time.max, tzinfo=UTC)
        )

    limit = min(max(limit, 1), settings.page_size)
    offset = max(offset, 0)
    visible = [Agent.private_conversations.is_(False), *conditions]
    total = (
        await db.scalar(
            select(func.count())
            .select_from(Conversation)
            .join(Agent, Agent.id == Conversation.agent_id)
            .where(*visible)
        )
    ) or 0
    total_including_private = (
        await db.scalar(
            select(func.count())
            .select_from(Conversation)
            .join(Agent, Agent.id == Conversation.agent_id)
            .where(*conditions)
        )
    ) or 0
    has_message = (
        select(Message.id).where(Message.conversation_id == Conversation.id).exists()
    )
    total_with_messages = (
        await db.scalar(
            select(func.count())
            .select_from(Conversation)
            .join(Agent, Agent.id == Conversation.agent_id)
            .where(*conditions, has_message)
        )
    ) or 0
    rows = (
        await db.execute(
            select(Conversation, Agent.name, User.name, User.email, ApiKey.name)
            .join(Agent, Agent.id == Conversation.agent_id)
            .outerjoin(User, User.id == Conversation.user_id)
            .outerjoin(ApiKey, ApiKey.id == Conversation.api_key_id)
            .where(*visible)
            .order_by(Conversation.updated_at.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return AdminConversationPage(
        items=[
            AdminConversationOut(
                id=conversation.id,
                title=conversation.title,
                agent_id=conversation.agent_id,
                agent_name=agent_name,
                user_id=conversation.user_id,
                user_name=user_name or "",
                user_email=user_email or "",
                api_key_name=api_key_name,
                created_at=conversation.created_at,
                updated_at=conversation.updated_at,
            )
            for conversation, agent_name, user_name, user_email, api_key_name in rows
        ],
        total=total,
        total_including_private=total_including_private,
        total_with_messages=total_with_messages,
        limit=limit,
        offset=offset,
    )


@router.get("/conversations/{conversation_id}", response_model=AdminConversationDetail)
async def get_conversation(
    conversation_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> AdminConversationDetail:
    conversation, agent, user, key = await _visible(db, conversation_id)
    messages = (
        await db.scalars(
            select(Message)
            .where(Message.conversation_id == conversation.id)
            .order_by(Message.created_at, Message.id)
        )
    ).all()
    owner_label = user.email if user is not None else "public-api"
    detail = AdminConversationDetail(
        id=conversation.id,
        title=conversation.title,
        agent_id=conversation.agent_id,
        agent_name=agent.name,
        user_id=conversation.user_id,
        user_name=user.name if user is not None else "",
        user_email=user.email if user is not None else "",
        api_key_name=key.name if key is not None else None,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        messages=[ChatMessageOut.model_validate(row) for row in messages],
    )
    db.add(
        ConversationView(
            admin_id=admin.id,
            admin_email=admin.email,
            conversation_id=conversation.id,
            conversation_title=conversation.title,
            agent_name=agent.name,
            owner_email=owner_label,
        )
    )
    await db.commit()
    return detail
