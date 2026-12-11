from __future__ import annotations

import logging
import uuid

from arq import create_pool
from arq.connections import ArqRedis, RedisSettings

from app.core.config import settings

log = logging.getLogger(__name__)

# The worker refreshes this key every HEALTH_CHECK seconds while it runs.
WORKER_HEALTH_KEY = "arq:worker-health"

_pool: ArqRedis | None = None


async def get_pool() -> ArqRedis:
    global _pool
    if _pool is None:
        _pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    return _pool


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.aclose()
    _pool = None


async def enqueue_ingest(document_id: uuid.UUID) -> None:
    try:
        pool = await get_pool()
        await pool.enqueue_job("ingest_document", str(document_id))
    except Exception as exc:
        log.error("could not enqueue ingestion for %s: %s", document_id, exc)


async def enqueue_evaluation(run_id: uuid.UUID) -> None:
    try:
        pool = await get_pool()
        await pool.enqueue_job("evaluate_agent", str(run_id))
    except Exception as exc:
        log.error("could not enqueue evaluation %s: %s", run_id, exc)


async def enqueue_sync(connector_id: uuid.UUID, actor_email: str = "") -> None:
    try:
        pool = await get_pool()
        await pool.enqueue_job("sync_connector", str(connector_id), actor_email)
    except Exception as exc:
        log.error("could not enqueue connector sync for %s: %s", connector_id, exc)
