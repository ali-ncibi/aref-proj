"""Shared result value for one agent run."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class RunOutcome:
    text: str = ""
    citations: list[dict[str, Any]] = field(default_factory=list)
    # Every document that the tools returned to the model.
    retrieved_documents: list[str] = field(default_factory=list)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    embedding_tokens: int = 0
    error: str | None = None
    error_code: str = "run_failed"
    truncated: bool = False
