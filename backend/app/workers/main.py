"""ARQ worker: ingestion, connector syncs and usage roll-ups."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from arq import cron
from arq import func as arq_func
from arq.connections import RedisSettings
from sqlalchemy import func, select

from app.core.config import settings
from app.db.models import UsageEvent
from app.db.session import dispose_engine, get_sessionmaker
from app.ingestion.connectors import sync_connector as run_connector_sync
from app.services.evaluations import recover_stale_runs, run_evaluation
from app.services.ingestion import ingest_document as run_ingest
from app.services.quota import token_key
from app.workers.queue import WORKER_HEALTH_KEY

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
    """Refill the Redis token counters from Postgres. Postgres stays the truth."""
    if not ctx.get("redis"):
        return
    redis = ctx["redis"]
    start = datetime.now(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    async with get_sessionmaker()() as db:
        rows = (
            await db.execute(
                select(
                    UsageEvent.user_id,
                    UsageEvent.agent_id,
                    func.coalesce(func.sum(UsageEvent.total_tokens), 0),
                )
                .where(UsageEvent.created_at >= start)
                .group_by(UsageEvent.user_id, UsageEvent.agent_id)
            )
        ).all()
    for user_id, agent_id, total in rows:
        if user_id is None or agent_id is None:
            continue
        key = token_key(user_id, agent_id)
        await redis.set(key, int(total), ex=60 * 60 * 24 * 40)
    log.info("usage roll-up refreshed %s counters", len(rows))


async def close_stale_evaluations(ctx: dict[str, Any]) -> None:
    """Free agents whose evaluation worker died, without an admin visit."""
    try:
        closed = await recover_stale_runs(ctx.get("redis"))
        if closed:
            log.warning("closed %s stale evaluation runs", closed)
    except Exception as exc:  # a reaper failure must not stop the worker
        log.warning("could not check stale evaluation runs: %s", exc)


async def startup(ctx: dict[str, Any]) -> None:
    # ARQ puts its own Redis pool in ctx["redis"]; do not replace it.
    # Close evaluations that a previous worker left running.
    await close_stale_evaluations(ctx)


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
        cron(rollup_usage, hour=1, minute=0),
        # Runs every minute; a run is only closed after EVAL_STALE_SECONDS.
        cron(close_stale_evaluations, second=0),
    ]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    # Short enough for the health page to see a dead worker within a minute.
    health_check_key = WORKER_HEALTH_KEY
    health_check_interval = 30
    max_jobs = 4
    job_timeout = 900
