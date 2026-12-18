"""Connector request and response shapes owned by the connector service."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ConnectorOut(ORMModel):
    id: uuid.UUID
    knowledge_base_id: uuid.UUID
    kind: str
    name: str
    folder_id: str
    account_email: str
    enabled: bool
    has_credentials: bool = False
    last_sync_at: datetime | None = None
    last_error: str | None = None
    files_listed: int = 0
    files_copied: int = 0
    files_skipped: int = 0
    files_failed: int = 0


class ConnectorCreate(BaseModel):
    knowledge_base_id: uuid.UUID
    kind: Literal["drive"] = "drive"
    name: str = ""
    folder_id: str = Field(default="", max_length=200)


class ConnectorUpdate(BaseModel):
    name: str | None = None
    folder_id: str | None = Field(default=None, max_length=200)
    enabled: bool | None = None


class ConnectorAppOut(ORMModel):
    kind: str
    client_id: str
    has_client_secret: bool = False
    scopes: str
    redirect_url: str
    enabled: bool


class ConnectorAppUpdate(BaseModel):
    client_id: str = ""
    client_secret: str | None = None
    redirect_url: str = ""
    enabled: bool = True
