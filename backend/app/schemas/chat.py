from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.config import settings
from app.schemas.base import ORMModel
from app.schemas.documents import Citation


class GrantedAgent(BaseModel):
    id: uuid.UUID
    name: str
    description: str
    daily_message_limit: int | None = None
    monthly_token_limit: int | None = None
    expires_at: datetime | None = None
    messages_used_today: int = 0
    tokens_used_this_month: int = 0


class ConversationCreate(BaseModel):
    agent_id: uuid.UUID
    title: str = "New conversation"


class ConversationUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class ConversationOut(ORMModel):
    id: uuid.UUID
    agent_id: uuid.UUID
    agent_version_id: uuid.UUID
    title: str
    created_at: datetime
    updated_at: datetime


class ChatMessageOut(ORMModel):
    id: uuid.UUID
    role: str
    content: str
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    feedback: str = ""
    feedback_note: str = ""
    created_at: datetime


class MessageFeedbackUpdate(BaseModel):
    feedback: Literal["up", "down", "none"]
    note: str = Field(default="", max_length=2000)


class ConversationDetail(ConversationOut):
    agent_name: str
    messages: list[ChatMessageOut]


class AdminConversationOut(BaseModel):
    id: uuid.UUID
    title: str
    agent_id: uuid.UUID
    agent_name: str
    user_id: uuid.UUID | None = None
    user_name: str
    user_email: str
    api_key_name: str | None = None
    created_at: datetime
    updated_at: datetime


class AdminConversationDetail(AdminConversationOut):
    messages: list[ChatMessageOut] = Field(default_factory=list)


class AdminConversationPage(BaseModel):
    items: list[AdminConversationOut] = Field(default_factory=list)
    total: int = 0
    total_including_private: int = 0
    total_with_messages: int = 0
    limit: int = settings.page_size
    offset: int = 0


class ConversationViewOut(ORMModel):
    id: uuid.UUID
    admin_email: str
    conversation_id: uuid.UUID | None = None
    conversation_title: str
    agent_name: str
    owner_email: str
    viewed_at: datetime


class ConversationViewPage(BaseModel):
    items: list[ConversationViewOut] = Field(default_factory=list)
    total: int = 0
    limit: int = settings.page_size
    offset: int = 0


class ConversationViewFilters(BaseModel):
    admins: list[str] = Field(default_factory=list)
    agents: list[str] = Field(default_factory=list)


class SendMessageRequest(BaseModel):
    content: str = Field(min_length=1, max_length=20000)
