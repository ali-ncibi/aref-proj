"""Public OAuth callback for connector accounts.

The browser arrives here from Google, so no session is required. The signed-in
admin and the connector are read from the one-time state kept in Redis.
"""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import RedirectResponse

from app.api.deps import DbSession
from app.services import connectors

router = APIRouter(tags=["connectors"])


@router.get("/connectors/oauth/callback")


async def drive_oauth_callback(
    db: DbSession,
    code: str = "",
    state: str = "",
    error: str = "",
) -> RedirectResponse:
    url = await connectors.complete_drive_oauth(db, code=code, state=state, error=error)
    return RedirectResponse(url)
