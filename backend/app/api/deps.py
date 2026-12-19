"""HTTP dependencies: signed-in user, admin roles and public API key."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.public_access import origin_allowed
from app.core.config import settings
from app.core.security import decode_session_token, hash_api_key
from app.data.grants import EffectiveGrant, resolve_grant
from app.data.models.identity import ApiKey, Tenant, User
from app.data.session import get_db
from app.data.tenant import reset_scope, set_auth_scope, set_platform, set_tenant


def _unauthorized(message: str = "Sign in to continue.") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"code": "unauthenticated", "message": message},
    )


async def _scoped_user(request: Request, db: AsyncSession) -> User:
    """Find the user, then set the tenant that the database enforces."""
    token = request.cookies.get(settings.session_cookie)
    if not token:
        header = request.headers.get("authorization", "")
        if header.lower().startswith("bearer "):
            token = header[7:]
    if not token:
        raise _unauthorized()
    payload = decode_session_token(token)
    if not payload or not payload.get("sub"):
        raise _unauthorized("Your session ended. Sign in again.")
    try:
        user_id = uuid.UUID(str(payload["sub"]))
    except ValueError:
        raise _unauthorized() from None

    await set_auth_scope(db)
    user = await db.get(User, user_id)
    if user is None or not user.is_active:
        raise _unauthorized("This account is not active.")
    if user.tenant_id is not None:
        tenant = await db.get(Tenant, user.tenant_id)
        if tenant is None or tenant.status != "active":
            raise _unauthorized("This workspace is disabled.")
        await set_tenant(db, user.tenant_id)
    else:
        if not user.is_platform_admin:
            raise _unauthorized("This account has no workspace.")
        await set_platform(db)
    return user


async def get_current_user(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> AsyncIterator[User]:
    """Yield the user with the tenant scope set, and clear it afterwards."""
    try:
        yield await _scoped_user(request, db)
    finally:
        await reset_scope(db)


async def require_admin(user: Annotated[User, Depends(get_current_user)]) -> User:
    """An admin of one tenant. A platform admin uses the platform endpoints."""
    if user.role != "admin" or user.tenant_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "admin_required", "message": "Admins only."},
        )
    return user


async def require_staff(user: Annotated[User, Depends(get_current_user)]) -> User:
    """A tenant admin or a platform admin. For the health page."""
    if user.is_platform_admin or (user.role == "admin" and user.tenant_id is not None):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={"code": "admin_required", "message": "Admins only."},
    )


async def require_platform(user: Annotated[User, Depends(get_current_user)]) -> User:
    if not user.is_platform_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "platform_required", "message": "Platform admins only."},
        )
    return user


async def agent_access(
    agent_id: uuid.UUID,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> EffectiveGrant:
    grant = await resolve_grant(db, user.id, agent_id)
    if grant is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "no_grant", "message": "You have no access to this agent."},
        )
    return grant


CurrentUser = Annotated[User, Depends(get_current_user)]
AdminUser = Annotated[User, Depends(require_admin)]
StaffUser = Annotated[User, Depends(require_staff)]
PlatformUser = Annotated[User, Depends(require_platform)]
DbSession = Annotated[AsyncSession, Depends(get_db)]
AgentGrant = Annotated[EffectiveGrant, Depends(agent_access)]


def _public_unauthorized() -> HTTPException:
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
            raise _public_unauthorized()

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
            raise _public_unauthorized()
        tenant = await db.get(Tenant, key.tenant_id)
        if tenant is None:
            raise _public_unauthorized()
        if tenant.status != "active":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "tenant_disabled", "message": "This workspace is disabled."},
            )

        await set_tenant(db, key.tenant_id)
        if not key.is_active:
            raise _public_unauthorized()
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
            request.state.public_cors_origin = origin

        if key.last_used_at is None or (now - key.last_used_at).total_seconds() >= 60:
            key.last_used_at = now
            await db.commit()
        yield key
    finally:
        await reset_scope(db)


PublicKey = Annotated[ApiKey, Depends(get_public_key)]
