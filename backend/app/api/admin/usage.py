from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter

from app.api.deps import AdminUser, DbSession
from app.schemas.ops import UsageSummary
from app.services import usage as usage_service

router = APIRouter(prefix="/usage")


@router.get("", response_model=UsageSummary)
async def usage_summary(
    admin: AdminUser,
    db: DbSession,
    days: int = 30,
    period: Literal["day", "week", "month"] = "day",
    agent_id: uuid.UUID | None = None,
    exclude_evaluations: bool = False,
) -> UsageSummary:
    since = datetime.now(UTC) - timedelta(days=max(1, min(days, 365)))
    data = await usage_service.summary(
        db,
        period=period,
        since=since,
        agent_id=agent_id,
        exclude_evaluations=exclude_evaluations,
    )
    return UsageSummary(**data)
