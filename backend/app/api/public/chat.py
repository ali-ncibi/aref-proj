"""Public API for published agents.

Every request needs an agent-scoped API key. Limits, origin rules and quotas
apply before a stream starts, so a blocked caller gets an HTTP error with a
useful status and code.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Response
from fastapi.responses import StreamingResponse

from app.api.deps import DbSession, PublicKey
from app.schemas import (
    PublicAgentOut,
    PublicChatRequest,
    PublicChatResponse,
    PublicConversationOut,
    PublicFeedbackOut,
    PublicFeedbackUpdate,
)
from app.services import public_chat as chat_service
from app.services.chat import SSE_HEADERS, stream_reply

router = APIRouter(prefix="/public/v1", tags=["public"])


@router.get("/agent", response_model=PublicAgentOut)


async def public_agent(key: PublicKey, db: DbSession) -> PublicAgentOut:
    return await chat_service.agent_info(db, key)


@router.get("/conversations/{conversation_id}", response_model=PublicConversationOut)


async def public_conversation(
    conversation_id: uuid.UUID, key: PublicKey, db: DbSession
) -> PublicConversationOut:
    """Return the visitor's messages so a new tab can show the same chat."""
    return await chat_service.conversation_messages(db, key, conversation_id)


@router.post("/chat", response_model=PublicChatResponse)


async def public_chat(
    body: PublicChatRequest,
    response: Response,
    key: PublicKey,
    db: DbSession,
):
    plan = await chat_service.prepare_chat(db, key, body)
    if body.stream:
        return StreamingResponse(
            stream_reply(
                db=db,
                api_key=key,
                conversation=plan.conversation,
                agent=plan.agent,
                version=plan.version,
                content=plan.text,
            ),
            media_type="text/event-stream",
            headers={**SSE_HEADERS, **plan.rate_headers},
        )
    result = await chat_service.complete_chat(db, key, plan)
    for name, value in result.headers.items():
        response.headers[name] = value
    return result.response


@router.patch(
    "/conversations/{conversation_id}/messages/{message_id}/feedback",
    response_model=PublicFeedbackOut,
)


async def public_message_feedback(
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    body: PublicFeedbackUpdate,
    key: PublicKey,
    db: DbSession,
) -> PublicFeedbackOut:
    """Save a visitor's mark on an answer from the public chat."""
    return await chat_service.save_feedback(
        db, key, conversation_id, message_id, body
    )
