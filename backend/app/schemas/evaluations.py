from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.base import ORMModel


class EvalQuestionOut(ORMModel):
    id: uuid.UUID
    agent_id: uuid.UUID
    lang: str
    text: str
    company: str = ""
    reference_answer: str = ""
    selected: bool
    expected_document_id: uuid.UUID | None = None
    expect_absent: bool = False
    created_at: datetime


class EvalQuestionCreate(BaseModel):
    agent_id: uuid.UUID
    lang: Literal["en", "fr"] = "en"
    text: str = Field(min_length=1, max_length=2000)
    company: str = Field(default="", max_length=200)
    reference_answer: str = Field(default="", max_length=4000)
    expected_document_id: uuid.UUID | None = None
    expect_absent: bool = False


class EvalQuestionUpdate(BaseModel):
    text: str | None = Field(default=None, min_length=1, max_length=2000)
    company: str | None = Field(default=None, max_length=200)
    reference_answer: str | None = Field(default=None, max_length=4000)
    selected: bool | None = None
    expected_document_id: uuid.UUID | None = None
    expect_absent: bool | None = None


class EvalSelectionUpdate(BaseModel):
    agent_id: uuid.UUID
    lang: Literal["en", "fr"] = "en"
    selected: bool


class EvalResultOut(ORMModel):
    id: uuid.UUID
    question: str
    reference_answer: str = ""
    answer: str
    ok: bool
    correct: bool | None = None
    score_method: str = ""
    score_reason: str = ""
    retrieval_hit: bool | None = None
    duration_ms: int
    tools: list[dict[str, Any]] = Field(default_factory=list)
    citations: list[dict[str, Any]] = Field(default_factory=list)
    error: str | None = None
    feedback: str
    notes: str
    created_at: datetime


class EvalResultPage(BaseModel):
    items: list[EvalResultOut]
    total: int
    limit: int
    offset: int


class EvalFeedbackUpdate(BaseModel):
    feedback: Literal["up", "down", "none"]
    notes: str = ""


class EvalRunOut(ORMModel):
    id: uuid.UUID
    agent_id: uuid.UUID
    lang: str
    status: str
    total: int
    succeeded: int
    failed: int
    scored: int = 0
    correct: int = 0
    retrieval_total: int = 0
    retrieval_hits: int = 0
    error: str | None = None
    started_at: datetime
    finished_at: datetime | None = None


class EvalRunPage(BaseModel):
    items: list[EvalRunOut]
    total: int
    limit: int
    offset: int


class EvalRunCreate(BaseModel):
    agent_id: uuid.UUID
    lang: Literal["en", "fr"] = "en"
