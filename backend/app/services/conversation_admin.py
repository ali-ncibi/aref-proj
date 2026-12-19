"""Admin conversation browsing and read-logging use cases."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import DomainError
from app.data.models.agents import Agent
from app.data.models.conversations import Conversation, ConversationView, Message
from app.data.models.identity import ApiKey, User


class ConversationAdminError(DomainError):
    """A conversation admin use case cannot be completed."""

    statuses = {"not_found": 404}
    default_status = 404


@dataclass
class AdminConversationListItem:
    conversation: Conversation
    agent_name: str
    user_name: str
    user_email: str
    api_key_name: str | None


@dataclass
class AdminConversationPageData:
    items: list[AdminConversationListItem]
    total: int
    total_including_private: int
    total_with_messages: int
    limit: int
    offset: int


@dataclass
class AdminConversationDetailData:
    conversation: Conversation
    agent_name: str
    user_name: str
    user_email: str
    api_key_name: str | None
    messages: list[Message]


async def list_admin_conversations(
    db: AsyncSession,
    *,
    agent_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    since: date | None = None,
    until: date | None = None,
    limit: int = settings.page_size,
    offset: int = 0,
) -> AdminConversationPageData:
    conditions = []
    if agent_id is not None:
        conditions.append(Conversation.agent_id == agent_id)
    if user_id is not None:
        conditions.append(Conversation.user_id == user_id)
    if since is not None:
        conditions.append(Conversation.created_at >= datetime.combine(since, time.min, tzinfo=UTC))
    if until is not None:
        conditions.append(Conversation.created_at <= datetime.combine(until, time.max, tzinfo=UTC))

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
    has_message = select(Message.id).where(Message.conversation_id == Conversation.id).exists()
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
    return AdminConversationPageData(
        items=[
            AdminConversationListItem(
                conversation=conversation,
                agent_name=agent_name,
                user_name=user_name or "",
                user_email=user_email or "",
                api_key_name=api_key_name,
            )
            for conversation, agent_name, user_name, user_email, api_key_name in rows
        ],
        total=total,
        total_including_private=total_including_private,
        total_with_messages=total_with_messages,
        limit=limit,
        offset=offset,
    )


async def get_admin_conversation_detail(
    db: AsyncSession,
    conversation_id: uuid.UUID,
    *,
    admin_id: uuid.UUID,
    admin_email: str,
) -> AdminConversationDetailData:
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
        raise ConversationAdminError("not_found", "Conversation not found.")
    messages = list(
        (
            await db.scalars(
                select(Message)
                .where(Message.conversation_id == conversation.id)
                .order_by(Message.created_at, Message.id)
            )
        ).all()
    )
    owner_label = user.email if user is not None else "public-api"
    db.add(
        ConversationView(
            admin_id=admin_id,
            admin_email=admin_email,
            conversation_id=conversation.id,
            conversation_title=conversation.title,
            agent_name=agent.name,
            owner_email=owner_label,
        )
    )
    await db.commit()
    return AdminConversationDetailData(
        conversation=conversation,
        agent_name=agent.name,
        user_name=user.name if user is not None else "",
        user_email=user.email if user is not None else "",
        api_key_name=key.name if key is not None else None,
        messages=messages,
    )
