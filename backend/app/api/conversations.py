from __future__ import annotations

import uuid

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from app.api.deps import CurrentUser, DbSession
from app.schemas import (
    ChatMessageOut,
    ConversationCreate,
    ConversationDetail,
    ConversationOut,
    ConversationUpdate,
    MessageFeedbackUpdate,
    SendMessageRequest,
)
from app.services.chat import SSE_HEADERS, stream_reply
from app.services.conversations import (
    create_user_conversation,
    delete_user_conversation,
    get_user_conversation,
    get_user_conversation_detail,
    list_user_conversations,
    prepare_user_message,
    rename_user_conversation,
)
from app.services.conversations import set_message_feedback as save_message_feedback

router = APIRouter(tags=["chat"])


@router.post("/conversations", response_model=ConversationOut, status_code=201)


async def create_conversation(
    body: ConversationCreate, user: CurrentUser, db: DbSession
) -> ConversationOut:
    conversation = await create_user_conversation(
        db, user=user, agent_id=body.agent_id, title=body.title or ""
    )
    return ConversationOut.model_validate(conversation)


@router.get("/conversations", response_model=list[ConversationOut])


async def list_conversations(user: CurrentUser, db: DbSession) -> list[ConversationOut]:
    rows = await list_user_conversations(db, user.id)
    return [ConversationOut.model_validate(row) for row in rows]


@router.patch("/conversations/{conversation_id}", response_model=ConversationOut)


async def rename_conversation(
    conversation_id: uuid.UUID,
    body: ConversationUpdate,
    user: CurrentUser,
    db: DbSession,
) -> ConversationOut:
    conversation = await rename_user_conversation(
        db, conversation_id, user.id, body.title
    )
    return ConversationOut.model_validate(conversation)


@router.delete("/conversations/{conversation_id}", status_code=204)


async def delete_conversation(
    conversation_id: uuid.UUID, user: CurrentUser, db: DbSession
) -> None:
    await delete_user_conversation(db, conversation_id, user.id)


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)


async def get_conversation(
    conversation_id: uuid.UUID, user: CurrentUser, db: DbSession
) -> ConversationDetail:
    data = await get_user_conversation_detail(db, conversation_id, user.id)
    conversation = data.conversation
    return ConversationDetail(
        id=conversation.id,
        agent_id=conversation.agent_id,
        agent_version_id=conversation.agent_version_id,
        title=conversation.title,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        agent_name=data.agent_name,
        messages=[ChatMessageOut.model_validate(row) for row in data.messages],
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
    conversation = await get_user_conversation(db, conversation_id, user.id)
    message = await save_message_feedback(
        db,
        conversation=conversation,
        message_id=message_id,
        feedback=body.feedback,
        note=body.note,
        actor_id=user.id,
    )
    return ChatMessageOut.model_validate(message)


@router.post("/conversations/{conversation_id}/messages")


async def send_message(
    conversation_id: uuid.UUID,
    body: SendMessageRequest,
    user: CurrentUser,
    db: DbSession,
) -> StreamingResponse:
    run = await prepare_user_message(db, conversation_id, user.id, body.content)
    generator = stream_reply(
        db=db,
        user=user,
        conversation=run.conversation,
        agent=run.agent,
        version=run.version,
        grant=run.grant,
        content=run.content,
    )
    return StreamingResponse(generator, media_type="text/event-stream", headers=SSE_HEADERS)
