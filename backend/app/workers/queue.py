from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from arq import create_pool
from arq.connections import ArqRedis, RedisSettings
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.tenant import (
    current_scope,
    current_tenant,
    reset_scope,
    restore_scope,
    set_platform,
    set_tenant,
)
from app.db.models import Tenant
from app.db.session import get_sessionmaker

log = logging.getLogger(__name__)


@asynccontextmanager
async def scoped_session(tenant_id: uuid.UUID | None = None) -> AsyncIterator[AsyncSession]:
    """One session with a tenant scope, cleared before the connection returns.

    A job has no request behind it, so it must name its tenant. With no tenant
    and no request scope the platform scope is used, which reads every tenant.
    """
    async with get_sessionmaker()() as db:
        previous_tenant, previous_scope = current_tenant(), current_scope()
        scope = tenant_id or previous_tenant
        if scope is not None:
            await set_tenant(db, scope)
        else:
            await set_platform(db)
        try:
            yield db
        finally:
            await reset_scope(db)
            restore_scope(previous_tenant, previous_scope)


async def open_row_scope(db: AsyncSession, model: Any, row_id: Any) -> Any:
    """Read one row as the platform, then limit the session to its tenant.

    A job knows only an id. The row says which tenant owns the work, and every
    later query in the same session is limited to that tenant.
    """
    await set_platform(db)
    row = await db.get(model, row_id)
    tenant_id = getattr(row, "tenant_id", None) if row is not None else None
    if tenant_id is not None:
        await set_tenant(db, tenant_id)
    return row


async def tenant_ids(db: AsyncSession) -> list[uuid.UUID]:
    """Every active tenant. Leaves the session on the platform scope."""
    await set_platform(db)
    return list(
        await db.scalars(
            select(Tenant.id).where(Tenant.status == "active").order_by(Tenant.created_at)
        )
    )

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
