from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from app.agents.graph import delete_thread
from app.core.rbac import CurrentUser, DbSession
from app.db.models import Agent, AgentVersion, Conversation, Message
from app.schemas import (
    ChatMessageOut,
    ConversationCreate,
    ConversationDetail,
    ConversationOut,
    ConversationUpdate,
    MessageFeedbackUpdate,
    SendMessageRequest,
)
from app.services import quota
from app.services.chat import SSE_HEADERS, stream_reply
from app.services.grants import resolve_grant
from app.services.quota import QuotaError

router = APIRouter(tags=["chat"])


async def _own_conversation(db, conversation_id: uuid.UUID, user_id: uuid.UUID) -> Conversation:
    conversation = await db.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Conversation not found."},
        )
    return conversation


@router.post("/conversations", response_model=ConversationOut, status_code=201)
async def create_conversation(
    body: ConversationCreate, user: CurrentUser, db: DbSession
) -> ConversationOut:
    grant = await resolve_grant(db, user.id, body.agent_id)
    if grant is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "no_grant", "message": "You have no access to this agent."},
        )
    agent = await db.get(Agent, body.agent_id)
    if agent is None or agent.status != "published" or agent.published_version_id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_published", "message": "This agent is not published."},
        )
    conversation = Conversation(
        user_id=user.id,
        agent_id=agent.id,
        agent_version_id=agent.published_version_id,
        title=body.title or "New conversation",
    )
    db.add(conversation)
    await db.commit()
    await db.refresh(conversation)
    return ConversationOut.model_validate(conversation)


@router.get("/conversations", response_model=list[ConversationOut])
async def list_conversations(user: CurrentUser, db: DbSession) -> list[ConversationOut]:
    rows = (
        await db.scalars(
            select(Conversation)
            .where(Conversation.user_id == user.id)
            .order_by(Conversation.updated_at.desc())
            .limit(100)
        )
    ).all()
    return [ConversationOut.model_validate(row) for row in rows]


@router.patch("/conversations/{conversation_id}", response_model=ConversationOut)
async def rename_conversation(
    conversation_id: uuid.UUID,
    body: ConversationUpdate,
    user: CurrentUser,
    db: DbSession,
) -> ConversationOut:
    conversation = await _own_conversation(db, conversation_id, user.id)
    conversation.title = body.title.strip() or conversation.title
    await db.commit()
    await db.refresh(conversation)
    return ConversationOut.model_validate(conversation)


@router.delete("/conversations/{conversation_id}", status_code=204)
async def delete_conversation(
    conversation_id: uuid.UUID, user: CurrentUser, db: DbSession
) -> None:
    conversation = await _own_conversation(db, conversation_id, user.id)
    await db.delete(conversation)
    await db.commit()
    await delete_thread(conversation_id)


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
async def get_conversation(
    conversation_id: uuid.UUID, user: CurrentUser, db: DbSession
) -> ConversationDetail:
    conversation = await _own_conversation(db, conversation_id, user.id)
    agent = await db.get(Agent, conversation.agent_id)
    messages = (
        await db.scalars(
            select(Message)
            .where(Message.conversation_id == conversation.id)
            .order_by(Message.created_at, Message.id)
        )
    ).all()
    return ConversationDetail(
        id=conversation.id,
        agent_id=conversation.agent_id,
        agent_version_id=conversation.agent_version_id,
        title=conversation.title,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        agent_name=agent.name if agent else "",
        messages=[ChatMessageOut.model_validate(row) for row in messages],
    )


@router.patch(
    "/conversations/{conversation_id}/messages/{message_id}/feedback",
    response_model=ChatMessageOut,
)
async def set_message_feedback(
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    body: MessageFeedbackUpdate,
    user: CurrentUser,
    db: DbSession,
) -> ChatMessageOut:
    conversation = await _own_conversation(db, conversation_id, user.id)
    message = await db.get(Message, message_id)
    if message is None or message.conversation_id != conversation.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Message not found."},
        )
    if message.role != "assistant":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "not_answer", "message": "Only answers can get feedback."},
        )
    if body.feedback == "none":
        message.feedback = ""
        message.feedback_note = ""
        message.feedback_by = None
        message.feedback_at = None
    else:
        message.feedback = body.feedback
        # The note only explains a bad answer.
        message.feedback_note = body.note.strip() if body.feedback == "down" else ""
        message.feedback_by = user.id
        message.feedback_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(message)
    return ChatMessageOut.model_validate(message)


@router.post("/conversations/{conversation_id}/messages")
async def send_message(
    conversation_id: uuid.UUID,
    body: SendMessageRequest,
    user: CurrentUser,
    db: DbSession,
) -> StreamingResponse:
    conversation = await _own_conversation(db, conversation_id, user.id)
    agent = await db.get(Agent, conversation.agent_id)
    version = await db.get(AgentVersion, conversation.agent_version_id)
    if agent is None or version is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "stale_conversation",
                "message": "This agent version no longer exists.",
            },
        )

    if agent.status != "published":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "agent_archived", "message": "This agent is archived."},
        )

    grant = await resolve_grant(db, user.id, agent.id)
    if grant is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "access_revoked", "message": "Your access to this agent was revoked."},
        )

    # Reject early, before any stream bytes are sent.
    try:
        await quota.precheck(db, user.id, grant)
    except QuotaError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    await quota.reserve_message(user.id, agent.id)

    generator = stream_reply(
        db=db,
        user=user,
        conversation=conversation,
        agent=agent,
        version=version,
        grant=grant,
        content=body.content,
    )
    return StreamingResponse(generator, media_type="text/event-stream", headers=SSE_HEADERS)
