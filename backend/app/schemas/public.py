from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class PublicAgentOut(BaseModel):
    key_id: uuid.UUID
    name: str
    description: str = ""


class PublicCitation(BaseModel):
    title: str
    page: int | None = None
    snippet: str = ""
    number: int | None = None


class PublicChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=20000)
    conversation_id: uuid.UUID | None = None
    stream: bool = False


class PublicQuota(BaseModel):
    messages_used_today: int | None = None
    messages_limit: int | None = None
    tokens_used_this_month: int | None = None
    tokens_limit: int | None = None
    expires_at: datetime | None = None


class PublicChatResponse(BaseModel):
    conversation_id: uuid.UUID
    run_id: uuid.UUID | None = None
    message_id: uuid.UUID | None = None
    answer: str
    citations: list[PublicCitation] = Field(default_factory=list)
    quota: PublicQuota | None = None


class PublicFeedbackUpdate(BaseModel):
    feedback: Literal["up", "down", "none"]
    note: str = Field(default="", max_length=2000)


class PublicFeedbackOut(BaseModel):
    feedback: str = ""
    feedback_note: str = ""


class PublicMessage(BaseModel):
    id: uuid.UUID
    role: Literal["user", "assistant"]
    content: str
    citations: list[PublicCitation] = Field(default_factory=list)
    feedback: str = ""


class PublicConversationOut(BaseModel):
    id: uuid.UUID
    messages: list[PublicMessage] = Field(default_factory=list)
