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


class AgentCreate(BaseModel):
    name: str
    description: str = ""


class AgentUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    prompt: str | None = None
    model: str | None = None
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_tokens: int | None = Field(default=None, ge=1)
    step_cap: int | None = Field(default=None, ge=1, le=50)
    tools: list[AgentToolOut] | None = None
    knowledge_bases: list[KbScope] | None = None
    private_conversations: bool | None = None


class AgentVersionRestore(BaseModel):
    publish: bool = False


class PlaygroundRequest(BaseModel):
    message: str
