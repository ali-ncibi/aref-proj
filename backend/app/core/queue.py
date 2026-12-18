"""ARQ job queue: one pool for all services and the worker."""

from __future__ import annotations

import logging
import uuid
from typing import Any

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


async def enqueue_ingest(document_id: uuid.UUID) -> bool:
    """Queue one ingest per document.

    The job id is the document id, so a second reindex while a job waits does
    not add a duplicate, and it returns False. ARQ keeps the key of a finished
    job for an hour; that key is removed first, or a new reindex would be
    refused as a duplicate.
    """
    job_id = f"ingest:{document_id}"
    try:
        pool = await get_pool()
        # A job in the queue waits or runs. Then this file needs no second job.
        if await pool.zscore("arq:queue", job_id) is not None:
            return False
        # The job is not in the queue, so an old key is a finished job, or a
        # marker left by a worker that died. Both must go before a new job:
        # ARQ refuses an id that has a job key or a result key.
        await pool.delete(
            f"arq:job:{job_id}",
            f"arq:result:{job_id}",
            f"arq:in-progress:{job_id}",
        )
        job = await pool.enqueue_job(
            "ingest_document", str(document_id), _job_id=job_id
        )
        return job is not None
    except Exception as exc:
        log.error("could not enqueue ingestion for %s: %s", document_id, exc)
        return False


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


async def release_stuck_jobs(redis: Any) -> int:
    """Clear started markers that dead workers left on queued jobs.

    ARQ skips a job while its ``in-progress`` key exists, and a worker that dies
    mid-job never removes it. Only jobs still in the queue are touched.
    """
    if not redis:
        return 0
    job_ids = await redis.zrange("arq:queue", 0, -1)
    released = 0
    for raw in job_ids:
        job_id = raw.decode() if isinstance(raw, bytes) else str(raw)
        released += int(await redis.delete(f"arq:in-progress:{job_id}"))
    return released
