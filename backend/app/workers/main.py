"""ARQ worker: ingestion, connector syncs and usage roll-ups."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from arq import cron
from arq import func as arq_func
from arq.connections import RedisSettings

from app.core.config import settings
from app.core.queue import WORKER_HEALTH_KEY
from app.core.queue import release_stuck_jobs as release_queued_jobs
from app.core.tenant import reset_scope, set_tenant, tenant_ids
from app.db.session import dispose_engine, get_sessionmaker
from app.services.connectors import sync_connector as run_connector_sync
from app.services.documents import requeue_pending
from app.services.evaluations import recover_stale_runs, run_evaluation
from app.services.ingestion import ingest_document as run_ingest
from app.services.usage import refresh_redis_counters

log = logging.getLogger(__name__)


async def ingest_document(ctx: dict[str, Any], document_id: str) -> None:
    await run_ingest(uuid.UUID(document_id))


async def sync_connector(
    ctx: dict[str, Any], connector_id: str, actor_email: str = ""
) -> None:
    await run_connector_sync(uuid.UUID(connector_id), actor_email)


async def evaluate_agent(ctx: dict[str, Any], run_id: str) -> None:
    await run_evaluation(uuid.UUID(run_id), ctx.get("redis"))


async def rollup_usage(ctx: dict[str, Any]) -> None:
    """Refill the Redis token counters from Postgres."""
    redis = ctx.get("redis")
    if not redis:
        return
    refreshed = await refresh_redis_counters(redis)
    log.info("usage roll-up refreshed %s counters", refreshed)


async def close_stale_evaluations(ctx: dict[str, Any]) -> None:
    """Free agents whose evaluation worker died, without an admin visit."""
    try:
        tenants: list[uuid.UUID] = []
        async with get_sessionmaker()() as db:
            try:
                tenants = await tenant_ids(db)
            finally:
                await reset_scope(db)
        closed = 0
        for tenant in tenants:
            closed += await recover_stale_runs(ctx.get("redis"), tenant_id=tenant)
        if closed:
            log.warning("closed %s stale evaluation runs", closed)
    except Exception as exc:  # a reaper failure must not stop the worker
        log.warning("could not check stale evaluation runs: %s", exc)


async def requeue_stuck_ingests(ctx: dict[str, Any]) -> int:
    """Queue a pending document again when its job is gone.

    ARQ drops a job after its last try, and the document then waits for ever.
    The queue check inside enqueue_ingest keeps a running job single.
    """
    cutoff = datetime.now(UTC) - timedelta(seconds=settings.requeue_after_seconds)
    queued = 0
    async with get_sessionmaker()() as db:
        try:
            for tenant in await tenant_ids(db):
                await set_tenant(db, tenant)
                queued += await requeue_pending(
                    db, cutoff=cutoff, limit=settings.requeue_batch
                )
        finally:
            await reset_scope(db)
    if queued:
        log.warning("queued %s pending document(s) again", queued)
    return queued


async def release_stuck_jobs(ctx: dict[str, Any]) -> int:
    """Clear started markers that dead workers left on queued jobs."""
    return await release_queued_jobs(ctx.get("redis"))


async def startup(ctx: dict[str, Any]) -> None:
    # ARQ puts its own Redis pool in ctx["redis"]; do not replace it.
    # Close evaluations that a previous worker left running.
    await close_stale_evaluations(ctx)
    released = await release_stuck_jobs(ctx)
    if released:
        log.warning("released %s job(s) stuck by an earlier worker", released)


async def shutdown(ctx: dict[str, Any]) -> None:
    await dispose_engine()


class WorkerSettings:
    functions = [
        # A Docling conversion can run far longer than the default job timeout.
        arq_func(ingest_document, timeout=settings.ingest_job_timeout),
        arq_func(evaluate_agent, timeout=settings.eval_job_timeout),
        sync_connector,
        rollup_usage,
    ]
    cron_jobs = [
        cron(rollup_usage, hour=settings.usage_rollup_hour, minute=0),
        # Runs every minute; a run is only closed after EVAL_STALE_SECONDS.
        cron(close_stale_evaluations, second=0),
        # A pending document whose job was dropped is queued again.
        cron(requeue_stuck_ingests, second=15),
    ]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    # Short enough for the health page to see a dead worker within a minute.
    health_check_key = WORKER_HEALTH_KEY
    health_check_interval = settings.worker_health_interval
    max_jobs = settings.worker_max_jobs
    job_timeout = settings.worker_job_timeout
