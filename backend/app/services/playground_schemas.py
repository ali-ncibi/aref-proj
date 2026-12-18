"""Playground request and response shapes owned by the playground service."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class RunStepOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    kind: str
    name: str
    input: dict[str, Any]
    output: str
    latency_ms: int
    tokens: int
    created_at: datetime


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    status: str
    error: str | None = None
    prompt_tokens: int
    completion_tokens: int
    embedding_tokens: int = 0
    latency_ms: int
    started_at: datetime
    finished_at: datetime | None = None
    steps: list[RunStepOut] = Field(default_factory=list)


class QuotaOut(BaseModel):
    messages_used_today: int | None = None
    messages_limit: int | None = None
    tokens_used_this_month: int | None = None
    tokens_limit: int | None = None
    expires_at: datetime | None = None


class CitationOut(BaseModel):
    document_id: uuid.UUID
    title: str
    page: int | None = None
    snippet: str = ""
    number: int | None = None
    boxes: list[dict[str, Any]] = Field(default_factory=list)


class PlaygroundResult(BaseModel):
    answer: str
    citations: list[CitationOut]
    run: RunOut
