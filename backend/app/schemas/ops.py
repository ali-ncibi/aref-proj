from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class HealthOut(BaseModel):
    status: str
    version: str


class UsageBucket(BaseModel):
    period: str
    runs: int
    prompt_tokens: int
    completion_tokens: int
    embedding_tokens: int = 0
    total_tokens: int


class UsageSummary(BaseModel):
    buckets: list[UsageBucket]
    total_runs: int
    total_tokens: int
    embedding_tokens: int = 0
    total_cost_usd: float | None = None
    by_agent: list[dict[str, Any]] = Field(default_factory=list)
    by_user: list[dict[str, Any]] = Field(default_factory=list)


class HealthCheck(BaseModel):
    name: str
    ok: bool
    detail: str = ""
    latency_ms: int | None = None


class HealthReport(BaseModel):
    status: Literal["ok", "degraded"]
    checks: list[HealthCheck]
