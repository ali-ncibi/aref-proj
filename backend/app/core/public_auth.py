"""Authenticate public API requests with an agent-scoped key."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import hash_api_key
from app.core.tenant import reset_scope, set_auth_scope, set_tenant
from app.db.models import ApiKey, Tenant
from app.db.session import get_db
from app.services.public_access import origin_allowed


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"code": "invalid_api_key", "message": "This API key is not valid."},
        headers={"WWW-Authenticate": "Bearer"},
    )


def _key_from_request(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        key = header[7:].strip()
        if key:
            return key
    key = request.headers.get("x-api-key", "").strip()
    return key or None


async def get_public_key(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> AsyncIterator[ApiKey]:
    """Find the key, set its tenant, and check its status and origin rule."""
    try:
        token = _key_from_request(request)
        if not token or not token.startswith(settings.public_key_prefix):
            raise _unauthorized()

        # The key hash is looked up before the tenant is known, like sign-in.
        # A rotated key also matches its previous secret until the overlap ends.
        await set_auth_scope(db)
        now = datetime.now(UTC)
        digest = hash_api_key(token)
        key = await db.scalar(
            select(ApiKey).where(
                or_(
                    ApiKey.key_hash == digest,
                    and_(
                        ApiKey.previous_key_hash == digest,
                        ApiKey.previous_key_expires_at > now,
                    ),
                )
            )
        )
        if key is None:
            raise _unauthorized()
        tenant = await db.get(Tenant, key.tenant_id)
        if tenant is None:
            raise _unauthorized()
        if tenant.status != "active":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "tenant_disabled", "message": "This workspace is disabled."},
            )

        await set_tenant(db, key.tenant_id)
        if not key.is_active:
            raise _unauthorized()
        if key.expires_at is not None and key.expires_at <= datetime.now(UTC):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "key_expired", "message": "This API key has expired."},
            )

        origin = request.headers.get("origin")
        if origin and not origin_allowed(list(key.allowed_origins or []), origin):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "origin_not_allowed",
                    "message": "This site is not allowed to use this key.",
                },
            )
        if origin:
            # Tells the CORS middleware this response may expose itself.
            request.state.public_cors_origin = origin

        # One write a minute is enough for the admin "last used" column.
        if key.last_used_at is None or (now - key.last_used_at).total_seconds() >= 60:
            key.last_used_at = now
            await db.commit()
        yield key
    finally:
        await reset_scope(db)


PublicKey = Annotated[ApiKey, Depends(get_public_key)]
