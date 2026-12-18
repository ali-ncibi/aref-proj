from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.base import ORMModel


class McpToolOut(ORMModel):
    id: uuid.UUID
    name: str
    description: str
    enabled: bool
    used_by: list[str] = Field(default_factory=list)


class McpServerOut(ORMModel):
    id: uuid.UUID
    name: str
    url: str
    transport: str
    headers: dict[str, str] = Field(default_factory=dict)
    last_error: str | None = None
    tools: list[McpToolOut] = Field(default_factory=list)
    used_by: list[str] = Field(default_factory=list)


class McpServerCreate(BaseModel):
    name: str
    url: str
    transport: Literal["http", "sse"] = "http"
    headers: dict[str, str] = Field(default_factory=dict)


class McpServerUpdate(BaseModel):
    name: str | None = None
    url: str | None = None
    transport: Literal["http", "sse"] | None = None
    headers: dict[str, str] | None = None


class McpToolSelection(BaseModel):
    names: list[str] = Field(default_factory=list)


class BuiltinToolOut(BaseModel):
    name: str
    label: str
    description: str


class McpToolImpact(BaseModel):
    name: str
    agents: list[str] = Field(default_factory=list)


class McpRefreshOut(BaseModel):
    ok: bool
    detail: str = ""
    code: str | None = None
    removed: list[McpToolImpact] = Field(default_factory=list)


class ToolCatalog(BaseModel):
    builtin: list[BuiltinToolOut] = Field(default_factory=list)
    servers: list[McpServerOut] = Field(default_factory=list)
