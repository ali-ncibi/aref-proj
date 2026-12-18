from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.schemas.base import ORMModel


class KnowledgeBaseOut(ORMModel):
    id: uuid.UUID
    name: str
    description: str


class KnowledgeBaseCreate(BaseModel):
    name: str
    description: str = ""


class CategoryOut(ORMModel):
    id: uuid.UUID
    knowledge_base_id: uuid.UUID
    name: str


class CategoryCreate(BaseModel):
    name: str


class DocumentProgress(BaseModel):
    """Where a running ingest is, so a long file does not look stuck."""

    stage: Literal["queued", "reading", "marking", "indexing"]
    page_from: int | None = None
    page: int | None = None
    total_pages: int | None = None
    done: int | None = None
    total: int | None = None
    elapsed_seconds: int = 0


class DocumentOut(ORMModel):
    id: uuid.UUID
    knowledge_base_id: uuid.UUID
    category_id: uuid.UUID | None = None
    title: str
    filename: str
    content_type: str
    size_bytes: int
    source: str
    status: str
    error: str | None = None
    progress: DocumentProgress | None = None
    created_at: datetime
    updated_at: datetime


class ReindexOut(BaseModel):
    queued: int
