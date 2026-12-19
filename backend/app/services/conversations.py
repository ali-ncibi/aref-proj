"""Shared conversation use cases for internal chat and the public API."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import DomainError
from app.data.grants import EffectiveGrant, resolve_grant
from app.data.models.agents import Agent, AgentVersion
from app.data.models.conversations import Conversation, Message
from app.data.models.identity import ApiKey, User
from app.services import quota
from app.services.threads import clear_thread


class ConversationError(DomainError):
    """A conversation use case failed."""

    statuses = {
        "no_grant": 403,
        "access_revoked": 403,
        "stale_conversation": 409,
        "agent_archived": 409,
    }
    default_status = 404


class MessageNotFoundError(DomainError):
    """The message does not belong to the conversation."""

    default_status = 404

    def __init__(self) -> None:
        super().__init__("not_found", "Message not found.")


class NotAnswerError(DomainError):
    """Only assistant answers can receive feedback."""

    def __init__(self) -> None:
        super().__init__("not_answer", "Only answers can get feedback.")


@dataclass
class ConversationDetailData:
    conversation: Conversation
    agent_name: str
    messages: list[Message]


@dataclass
class UserMessageRun:
    conversation: Conversation
    agent: Agent
    version: AgentVersion
    grant: EffectiveGrant
    content: str


async def get_user_conversation(
    db: AsyncSession, conversation_id: uuid.UUID, user_id: uuid.UUID
) -> Conversation:
    conversation = await db.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user_id:
        raise ConversationError("not_found", "Conversation not found.")
    return conversation


async def get_visitor_conversation(
    db: AsyncSession, conversation_id: uuid.UUID, key: ApiKey
) -> Conversation:
    conversation = await db.get(Conversation, conversation_id)
    if (
        conversation is None
        or conversation.api_key_id != key.id
        or conversation.agent_id != key.agent_id
        or conversation.user_id is not None
    ):
        raise ConversationError("conversation_not_found", "Conversation not found.")
    return conversation


async def create_user_conversation(
    db: AsyncSession,
    *,
    user: User,
    agent_id: uuid.UUID,
    title: str = "",
) -> Conversation:
    grant = await resolve_grant(db, user.id, agent_id)
    if grant is None:
        raise ConversationError("no_grant", "You have no access to this agent.")
    agent = await db.get(Agent, agent_id)
    if agent is None or agent.status != "published" or agent.published_version_id is None:
        raise ConversationError("not_published", "This agent is not published.")
    conversation = Conversation(
        user_id=user.id,
        agent_id=agent.id,
        agent_version_id=agent.published_version_id,
        title=title or "New conversation",
    )
    db.add(conversation)
    await db.commit()
    await db.refresh(conversation)
    return conversation


async def list_user_conversations(db: AsyncSession, user_id: uuid.UUID) -> list[Conversation]:
    rows = await db.scalars(
        select(Conversation)
        .where(Conversation.user_id == user_id)
        .order_by(Conversation.updated_at.desc())
        .limit(100)
    )
    return list(rows.all())


async def rename_user_conversation(
    db: AsyncSession, conversation_id: uuid.UUID, user_id: uuid.UUID, title: str
) -> Conversation:
    conversation = await get_user_conversation(db, conversation_id, user_id)
    conversation.title = title.strip() or conversation.title
    await db.commit()
    await db.refresh(conversation)
    return conversation


async def delete_user_conversation(
    db: AsyncSession, conversation_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    conversation = await get_user_conversation(db, conversation_id, user_id)
    await db.delete(conversation)
    await db.commit()
    await clear_thread(conversation_id)


async def get_user_conversation_detail(
    db: AsyncSession, conversation_id: uuid.UUID, user_id: uuid.UUID
) -> ConversationDetailData:
    conversation = await get_user_conversation(db, conversation_id, user_id)
    agent = await db.get(Agent, conversation.agent_id)
    rows = await db.scalars(
        select(Message)
        .where(Message.conversation_id == conversation.id)
        .order_by(Message.created_at, Message.id)
    )
    return ConversationDetailData(
        conversation=conversation,
        agent_name=agent.name if agent else "",
        messages=list(rows.all()),
    )


async def prepare_user_message(
    db: AsyncSession, conversation_id: uuid.UUID, user_id: uuid.UUID, content: str
) -> UserMessageRun:
    """Check the agent and quota, reserve the message and return the run inputs."""
    conversation = await get_user_conversation(db, conversation_id, user_id)
    agent = await db.get(Agent, conversation.agent_id)
    version = await db.get(AgentVersion, conversation.agent_version_id)
    if agent is None or version is None:
        raise ConversationError("stale_conversation", "This agent version no longer exists.")
    if agent.status != "published":
        raise ConversationError("agent_archived", "This agent is archived.")
    grant = await resolve_grant(db, user_id, agent.id)
    if grant is None:
        raise ConversationError("access_revoked", "Your access to this agent was revoked.")
    await quota.precheck(db, user_id, grant)
    await quota.reserve_message(user_id, agent.id)
    return UserMessageRun(
        conversation=conversation,
        agent=agent,
        version=version,
        grant=grant,
        content=content,
    )


async def create_public_conversation(
    db: AsyncSession,
    *,
    key: ApiKey,
    agent: Agent,
    version_id: uuid.UUID,
    text: str,
) -> Conversation:
    first_line = next((line.strip() for line in text.splitlines() if line.strip()), text)
    conversation = Conversation(
        agent_id=agent.id,
        agent_version_id=version_id,
        user_id=None,
        api_key_id=key.id,
        title=first_line[:100] or "Public chat",
    )
    db.add(conversation)
    await db.commit()
    await db.refresh(conversation)
    return conversation


async def set_message_feedback(
    db: AsyncSession,
    *,
    conversation: Conversation,
    message_id: uuid.UUID,
    feedback: str,
    note: str = "",
    actor_id: uuid.UUID | None = None,
) -> Message:
    message = await db.get(Message, message_id)
    if message is None or message.conversation_id != conversation.id:
        raise MessageNotFoundError
    if message.role != "assistant":
        raise NotAnswerError
    if feedback == "none":
        message.feedback = ""
        message.feedback_note = ""
        message.feedback_by = None
        message.feedback_at = None
    else:
        message.feedback = feedback
        message.feedback_note = note.strip() if feedback == "down" else ""
        message.feedback_by = actor_id
        message.feedback_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(message)
    return message
