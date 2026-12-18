from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.core.config import settings


class ApiKeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    allowed_origins: list[str] = Field(default_factory=list)
    rate_limit_per_minute: int = Field(
        default=settings.public_rate_limit_per_minute, ge=1, le=100000
    )
    daily_message_limit: int | None = Field(default=None, ge=0)
    monthly_token_limit: int | None = Field(default=None, ge=0)
    expires_at: datetime | None = None


class ApiKeyUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    allowed_origins: list[str] | None = None
    rate_limit_per_minute: int | None = Field(default=None, ge=1, le=100000)
    daily_message_limit: int | None = Field(default=None, ge=0)
    monthly_token_limit: int | None = Field(default=None, ge=0)
    expires_at: datetime | None = None
    is_active: bool | None = None


class ApiKeyOut(BaseModel):
    id: uuid.UUID
    agent_id: uuid.UUID
    name: str
    prefix: str
    previous_prefix: str | None = None
    previous_key_expires_at: datetime | None = None
    allowed_origins: list[str] = Field(default_factory=list)
    rate_limit_per_minute: int
    daily_message_limit: int | None = None
    monthly_token_limit: int | None = None
    expires_at: datetime | None = None
    is_active: bool
    last_used_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    messages_used_today: int = 0
    tokens_used_this_month: int = 0


class ApiKeyCreated(ApiKeyOut):
    key: str


class ApiKeyRotate(BaseModel):
    overlap_minutes: int = Field(default=1440, ge=1, le=43200)
