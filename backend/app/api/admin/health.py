"""A small health view for the API, Postgres, Redis and the worker."""

from __future__ import annotations

import time

from fastapi import APIRouter
from sqlalchemy import text

from app.core.config import settings
from app.core.rbac import AdminUser, DbSession
from app.schemas import AdminHealthOut, HealthCheck
from app.workers.queue import WORKER_HEALTH_KEY, get_pool

router = APIRouter()

# The worker sets the key with a TTL just above its interval, so the age is read
# from the TTL: WORKER_HEALTH_INTERVAL + 1 outside, minus the TTL left inside.
WORKER_INTERVAL_SECONDS = settings.worker_health_interval + 1

def _elapsed_ms(start: float) -> int:
    return int((time.monotonic() - start) * 1000)


def queue_state(queued: int, wait: int) -> tuple[bool, str]:
    """Say how many jobs wait and how long the oldest one waits.

    A job that waits more than ``stuck_job_seconds`` is not moving, so the check
    fails and the health page does not show a stuck queue as healthy.
    """
    if not queued:
        return True, "No job in the queue."
    if wait < 60:
        detail = f"{queued} job(s) in the queue."
    elif wait < 3600:
        detail = f"{queued} job(s) in the queue, oldest waited {wait // 60} minute(s)."
    else:
        detail = f"{queued} job(s) in the queue, oldest waited {wait // 3600} hour(s)."
    if wait <= settings.stuck_job_seconds:
        return True, detail
    return False, f"{detail} The queue is stuck."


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
        oldest = await redis.zrange("arq:queue", 0, 0, withscores=True)
        # The score is the enqueue time in milliseconds.
        wait = int((time.time() * 1000 - oldest[0][1]) / 1000) if oldest else 0
        ok, detail = queue_state(queued, wait)
        checks.append(
            HealthCheck(
                name="Redis",
                ok=ok,
                detail=detail,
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
