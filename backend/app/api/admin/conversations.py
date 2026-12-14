from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, time

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select

from app.core.config import settings
from app.core.rbac import AdminUser, DbSession
from app.db.models import Agent, Conversation, ConversationView, Message, User
from app.schemas import (
    AdminConversationDetail,
    AdminConversationOut,
    AdminConversationPage,
    ChatMessageOut,
)

router = APIRouter()


async def _visible(
    db, conversation_id: uuid.UUID
) -> tuple[Conversation, Agent, User]:
    """Load a conversation and the rows its viewer needs, or fail as not found."""
    conversation = await db.get(Conversation, conversation_id)
    agent = await db.get(Agent, conversation.agent_id) if conversation else None
    user = await db.get(User, conversation.user_id) if conversation else None
    if conversation is None or agent is None or user is None or agent.private_conversations:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Conversation not found."},
        )
    return conversation, agent, user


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
            select(Conversation, Agent.name, User.name, User.email)
            .join(Agent, Agent.id == Conversation.agent_id)
            .join(User, User.id == Conversation.user_id)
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
                user_name=user_name,
                user_email=user_email,
                created_at=conversation.created_at,
                updated_at=conversation.updated_at,
            )
            for conversation, agent_name, user_name, user_email in rows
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
    conversation, agent, user = await _visible(db, conversation_id)
    messages = (
        await db.scalars(
            select(Message)
            .where(Message.conversation_id == conversation.id)
            .order_by(Message.created_at, Message.id)
        )
    ).all()
    detail = AdminConversationDetail(
        id=conversation.id,
        title=conversation.title,
        agent_id=conversation.agent_id,
        agent_name=agent.name,
        user_id=conversation.user_id,
        user_name=user.name,
        user_email=user.email,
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
            owner_email=user.email,
        )
    )
    await db.commit()
    return detail
