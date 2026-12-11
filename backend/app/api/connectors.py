"""Public OAuth callback for connector accounts.

The browser arrives here from Google, so no session is required. The signed-in
admin and the connector are read from the one-time state kept in Redis.
"""

from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter
from fastapi.responses import RedirectResponse

from app.api.admin.connectors import _app, callback_url, pop_oauth_state
from app.core.config import settings
from app.core.rbac import DbSession
from app.core.security import decrypt_secret, encrypt_secret
from app.db.models import Connector
from app.ingestion.drive import (
    DriveError,
    account_email,
    exchange_code,
)
from app.services.audit import record

router = APIRouter(tags=["connectors"])


def _target(path: str = "/admin/connectors", **params: str) -> str:
    base = f"{settings.public_url.rstrip('/')}{path}"
    return f"{base}?{urlencode(params)}" if params else base


@router.get("/connectors/oauth/callback")
async def drive_oauth_callback(
    db: DbSession,
    code: str = "",
    state: str = "",
    error: str = "",
) -> RedirectResponse:
    if error:
        return RedirectResponse(_target(error="denied"))
    pairing = await pop_oauth_state(state)
    if pairing is None:
        return RedirectResponse(_target(error="state"))
    connector_id, actor_email, path = pairing
    connector = await db.get(Connector, connector_id)
    app = await _app(db)
    secret = decrypt_secret(app.client_secret_encrypted) if app else None
    if connector is None or app is None or not secret:
        return RedirectResponse(_target(path, error="not_configured"))
    if not code:
        return RedirectResponse(_target(path, error="denied"))

    try:
        token = await exchange_code(app.client_id, secret, callback_url(app), code)
        refresh_token = str(token.get("refresh_token") or "")
        if not refresh_token:
            raise DriveError(
                "Google did not send a refresh token. Remove the app access in your "
                "Google account, then connect again."
            )
        email = await account_email(str(token.get("access_token") or ""))
    except DriveError as exc:
        return RedirectResponse(_target(path, error=str(exc)[:200]))

    connector.refresh_token_encrypted = encrypt_secret(refresh_token)
    connector.account_email = email
    connector.last_error = None
    await record(
        db,
        actor_email,
        "connector.connected",
        connector.name,
        f"Account: {email or 'unknown'}",
    )
    await db.commit()
    return RedirectResponse(_target(path, connected="1"))
