"""Agent request and response shapes owned by the agent service."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import settings


class AgentToolOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    kind: str
    config: dict[str, Any] = Field(default_factory=dict)


class KbScope(BaseModel):
    knowledge_base_id: uuid.UUID
    category_id: uuid.UUID | None = None


class AgentVersionOut(BaseModel):
    id: uuid.UUID
    version: int
    prompt: str
    model: str
    temperature: float
    max_tokens: int
    step_cap: int
    published_at: datetime | None = None
    created_at: datetime
    tools: list[AgentToolOut] = Field(default_factory=list)
    knowledge_bases: list[KbScope] = Field(default_factory=list)


class AgentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str
    status: str
    private_conversations: bool = False
    published_version_id: uuid.UUID | None = None
    updated_at: datetime


class AgentDetail(AgentOut):
    draft_version_id: uuid.UUID
    prompt: str = ""
    model: str = ""
    temperature: float = settings.default_temperature
    max_tokens: int = settings.max_output_tokens
    step_cap: int = settings.default_step_cap
    tools: list[AgentToolOut] = Field(default_factory=list)
    knowledge_bases: list[KbScope] = Field(default_factory=list)
    versions: list[AgentVersionOut] = Field(default_factory=list)
