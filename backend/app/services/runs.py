"""Run trace persistence for services that execute agents."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import RunStep

Step = dict[str, Any]
StepRecorder = Callable[[Step], Awaitable[None]]


async def save_step(
    session_factory: async_sessionmaker[AsyncSession],
    run_id: Any,
    *,
    kind: str,
    name: str,
    payload: dict[str, Any],
    output: str,
    latency_ms: int,
    tokens: int,
) -> None:
    """Write one run step in its own session."""
    async with session_factory() as db:
        db.add(
            RunStep(
                run_id=run_id,
                kind=kind,
                name=name,
                input=payload,
                output=output[:20000],
                latency_ms=latency_ms,
                tokens=tokens,
            )
        )
        await db.commit()


def step_recorder(
    session_factory: async_sessionmaker[AsyncSession], run_id: Any
) -> StepRecorder:
    """Return a callback the agent runner calls for each step it produces."""

    async def record(step: Step) -> None:
        await save_step(
            session_factory,
            run_id,
            kind=str(step.get("kind") or ""),
            name=str(step.get("name") or ""),
            payload=dict(step.get("payload") or {}),
            output=str(step.get("output") or ""),
            latency_ms=int(step.get("latency_ms") or 0),
            tokens=int(step.get("tokens") or 0),
        )

    return record
