"""A small health view for the API, Postgres, Redis and the worker."""

from __future__ import annotations

import time

from fastapi import APIRouter
from sqlalchemy import text

from app.core.rbac import AdminUser, DbSession
from app.schemas import AdminHealthOut, HealthCheck
from app.workers.queue import WORKER_HEALTH_KEY, get_pool

router = APIRouter()

# The worker sets the key with a TTL just above its 30 second interval.
WORKER_INTERVAL_SECONDS = 31


def _elapsed_ms(start: float) -> int:
    return int((time.monotonic() - start) * 1000)


@router.get("/health", response_model=AdminHealthOut)
async def system_health(admin: AdminUser, db: DbSession) -> AdminHealthOut:
    checks = [HealthCheck(name="API", ok=True, detail="The API answers requests.")]

    start = time.monotonic()
    try:
        await db.execute(text("select 1"))
        checks.append(
            HealthCheck(
                name="Database",
                ok=True,
                detail="Postgres answers queries.",
                latency_ms=_elapsed_ms(start),
            )
        )
    except Exception as exc:
        checks.append(HealthCheck(name="Database", ok=False, detail=str(exc)[:200]))

    start = time.monotonic()
    try:
        redis = await get_pool()
        await redis.ping()
        queued = await redis.zcard("arq:queue")
        checks.append(
            HealthCheck(
                name="Redis",
                ok=True,
                detail=f"{queued} job(s) in the queue.",
                latency_ms=_elapsed_ms(start),
            )
        )
    except Exception as exc:
        checks.append(HealthCheck(name="Redis", ok=False, detail=str(exc)[:200]))
        return AdminHealthOut(status="degraded", checks=checks)

    try:
        beat = await redis.get(WORKER_HEALTH_KEY)
        if beat is None:
            checks.append(
                HealthCheck(name="Worker", ok=False, detail="No heartbeat from the worker.")
            )
        else:
            ttl = await redis.ttl(WORKER_HEALTH_KEY)
            age = max(0, WORKER_INTERVAL_SECONDS - int(ttl))
            checks.append(
                HealthCheck(name="Worker", ok=True, detail=f"Last heartbeat {age} second(s) ago.")
            )
    except Exception as exc:
        checks.append(HealthCheck(name="Worker", ok=False, detail=str(exc)[:200]))

    status = "ok" if all(check.ok for check in checks) else "degraded"
    return AdminHealthOut(status=status, checks=checks)
