from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import StreamingResponse

from app.api.errors import to_http
from app.core.rbac import CurrentUser, DbSession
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
    ConversationError,
    MessageNotFoundError,
    NotAnswerError,
    create_user_conversation,
    delete_user_conversation,
    get_user_conversation,
    get_user_conversation_detail,
    list_user_conversations,
    prepare_user_message,
    rename_user_conversation,
)
from app.services.conversations import set_message_feedback as save_message_feedback
from app.services.quota import QuotaError

router = APIRouter(tags=["chat"])

_CONVERSATION_STATUS = {
    "no_grant": status.HTTP_403_FORBIDDEN,
    "access_revoked": status.HTTP_403_FORBIDDEN,
    "stale_conversation": status.HTTP_409_CONFLICT,
    "agent_archived": status.HTTP_409_CONFLICT,
}


def _conversation_error(exc: ConversationError) -> HTTPException:
    return to_http(exc, _CONVERSATION_STATUS, default=status.HTTP_404_NOT_FOUND)


@router.post("/conversations", response_model=ConversationOut, status_code=201)
async def create_conversation(
    body: ConversationCreate, user: CurrentUser, db: DbSession
) -> ConversationOut:
    try:
        conversation = await create_user_conversation(
            db, user=user, agent_id=body.agent_id, title=body.title or ""
        )
    except ConversationError as exc:
        raise _conversation_error(exc) from exc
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
    try:
        conversation = await rename_user_conversation(
            db, conversation_id, user.id, body.title
        )
    except ConversationError as exc:
        raise _conversation_error(exc) from exc
    return ConversationOut.model_validate(conversation)


@router.delete("/conversations/{conversation_id}", status_code=204)
async def delete_conversation(
    conversation_id: uuid.UUID, user: CurrentUser, db: DbSession
) -> None:
    try:
        await delete_user_conversation(db, conversation_id, user.id)
    except ConversationError as exc:
        raise _conversation_error(exc) from exc


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
async def get_conversation(
    conversation_id: uuid.UUID, user: CurrentUser, db: DbSession
) -> ConversationDetail:
    try:
        data = await get_user_conversation_detail(db, conversation_id, user.id)
    except ConversationError as exc:
        raise _conversation_error(exc) from exc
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
    try:
        conversation = await get_user_conversation(db, conversation_id, user.id)
        message = await save_message_feedback(
            db,
            conversation=conversation,
            message_id=message_id,
            feedback=body.feedback,
            note=body.note,
            actor_id=user.id,
        )
    except ConversationError as exc:
        raise _conversation_error(exc) from exc
    except MessageNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Message not found."},
        ) from exc
    except NotAnswerError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "not_answer", "message": "Only answers can get feedback."},
        ) from exc
    return ChatMessageOut.model_validate(message)


@router.post("/conversations/{conversation_id}/messages")
async def send_message(
    conversation_id: uuid.UUID,
    body: SendMessageRequest,
    user: CurrentUser,
    db: DbSession,
) -> StreamingResponse:
    try:
        run = await prepare_user_message(
            db, conversation_id, user.id, body.content
        )
    except ConversationError as exc:
        raise _conversation_error(exc) from exc
    except QuotaError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": exc.code, "message": exc.message},
        ) from exc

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
