"""Live progress of a running ingest, kept in Redis for the knowledge page.

One key per document holds the stage and the page or passage the worker is on.
The knowledge page reads it while a document is pending, so a long file shows
motion instead of one "pending" badge for nine minutes.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
import uuid
from datetime import datetime
from typing import Any

from app.core.config import settings
from app.core.queue import get_pool
from app.core.tenant import current_tenant

log = logging.getLogger(__name__)

# The key is cleared when a job starts again; the TTL only covers a dead worker.
STAGES = ("queued", "reading", "marking", "indexing")


class DocumentProgress(dict[str, Any]):
    """Where a running ingest is, so a long file does not look stuck.

    A mapping keeps the service independent of API response models; attribute
    access keeps callers simple.
    """

    def __init__(self, **fields: Any) -> None:
        super().__init__(**fields)

    def __getattr__(self, name: str) -> Any:
        try:
            return self[name]
        except KeyError as exc:
            raise AttributeError(name) from exc


def progress_key(document_id: uuid.UUID, tenant_id: uuid.UUID | None = None) -> str:
    """One key per document, inside its tenant so a read cannot cross over."""
    tenant = tenant_id or current_tenant()
    return f"ingest:{tenant or 'none'}:progress:{document_id}"


async def write(
    document_id: uuid.UUID, fields: dict[str, Any], tenant_id: uuid.UUID | None = None
) -> None:
    try:
        pool = await get_pool()
        await pool.set(
            progress_key(document_id, tenant_id),
            json.dumps(fields),
            ex=settings.ingest_progress_ttl,
        )
    except Exception as exc:  # progress must never fail an ingest
        log.debug("could not save ingest progress for %s: %s", document_id, exc)


async def read_many(ids: list[uuid.UUID]) -> dict[str, dict[str, Any]]:
    """Saved states keyed by document id. A document with no state is left out."""
    if not ids:
        return {}
    try:
        pool = await get_pool()
        values = await pool.mget(*[progress_key(item) for item in ids])
    except Exception as exc:
        log.debug("could not read ingest progress: %s", exc)
        return {}
    found: dict[str, dict[str, Any]] = {}
    for item, raw in zip(ids, values, strict=True):
        if not raw:
            continue
        try:
            state = json.loads(raw)
        except ValueError:
            continue
        if isinstance(state, dict):
            found[str(item)] = state
    return found


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def to_progress(raw: dict[str, Any], pending_since: datetime | None) -> DocumentProgress | None:
    """Shape one saved state for the API.

    A state older than the pending status belongs to an earlier run, so it is
    dropped: the page of the last run would move the wrong way.
    """
    started = raw.get("started_at")
    if not isinstance(started, int | float):
        return None
    if pending_since is not None and started < pending_since.timestamp():
        return None
    stage = raw.get("stage")
    if stage not in STAGES:
        return None
    return DocumentProgress(
        stage=stage,
        page_from=_int(raw.get("page_from")),
        page=_int(raw.get("page")),
        total_pages=_int(raw.get("total_pages")),
        done=_int(raw.get("done")),
        total=_int(raw.get("total")),
        elapsed_seconds=max(0, int(time.time() - started)),
    )


class IngestProgress:
    """Collect progress from the worker thread and save the latest state.

    Docling runs in a thread, so ``update`` only records the new fields and
    hands the write to the event loop of the job.
    """

    def __init__(self, document_id: uuid.UUID) -> None:
        self.document_id = document_id
        # The parse thread has no request context, so keep the tenant here.
        self.tenant_id = current_tenant()
        self._lock = threading.Lock()
        self._state: dict[str, Any] = {"stage": "queued", "started_at": time.time()}
        try:
            self._loop: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
        except RuntimeError:
            self._loop = None

    def update(self, **fields: Any) -> None:
        """Record new fields and save them. Safe to call from the parse thread."""
        with self._lock:
            self._state.update(fields)
            payload = dict(self._state)
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            asyncio.run_coroutine_threadsafe(
                write(self.document_id, payload, self.tenant_id), loop
            )
        except RuntimeError:  # the loop closed between the check and the call
            pass
