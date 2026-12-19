from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import CurrentUser, DbSession
from app.schemas.ops import UsageSummary
from app.services import usage as usage_service
from app.services.quota import month_start

router = APIRouter(tags=["usage"])


@router.get("/usage", response_model=UsageSummary)
async def my_usage(user: CurrentUser, db: DbSession) -> UsageSummary:
    data = await usage_service.summary(db, period="day", since=month_start(), user_id=user.id)
    return UsageSummary(**data)
