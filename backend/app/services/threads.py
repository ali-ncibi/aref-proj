"""Service boundary for conversation graph threads and checkpoints."""

from __future__ import annotations

import uuid
from collections.abc import Iterable

from app.runtime import (
    close_checkpointer,
    delete_thread,
    delete_threads,
    init_checkpointer,
    invalidate,
)


async def start_checkpoints() -> None:
    await init_checkpointer()


async def stop_checkpoints() -> None:
    await close_checkpointer()


async def clear_thread(thread_id: uuid.UUID | str) -> None:
    await delete_thread(thread_id)


async def clear_threads(thread_ids: Iterable[uuid.UUID | str]) -> None:
    await delete_threads(thread_ids)


def clear_agent_cache(agent_id: uuid.UUID) -> None:
    invalidate(agent_id)


__all__ = [
    "clear_agent_cache",
    "clear_thread",
    "clear_threads",
    "start_checkpoints",
    "stop_checkpoints",
]
