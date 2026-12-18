"""OIDC sign-in: discovery, authorization redirect and callback user lookup."""

from __future__ import annotations

import base64
import hashlib
import secrets
import uuid

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.http import httpx_client
from app.core.config import settings
from app.core.errors import DomainError
from app.core.security import create_state_token, decrypt_secret, read_state_token
from app.data.models import Tenant, User
from app.data.tenant import reset_scope, set_auth_scope, set_tenant


class OidcError(DomainError):
    """A single sign-on request cannot be completed."""


async def _discovery(issuer: str) -> dict:
    if not issuer:
        raise OidcError("oidc_disabled", "Single sign-on is not set up.")
    url = issuer.rstrip("/") + "/.well-known/openid-configuration"
    try:
        async with httpx_client(timeout=10) as client:
            response = await client.get(url)
            response.raise_for_status()
            return response.json()
    except Exception as exc:
        raise OidcError(
            "oidc_unreachable", f"Identity provider error: {exc}"
        ) from exc


def callback_url(tenant: Tenant) -> str:
    return tenant.oidc_redirect_url or (
        settings.public_url.rstrip("/") + "/api/auth/oidc/callback"
    )


async def start_login(db: AsyncSession, tenant_slug: str) -> tuple[str, str]:
    """Return the identity provider URL and the state token for one tenant."""
    try:
        await set_auth_scope(db)
        row = await db.scalar(
            select(Tenant).where(Tenant.slug == tenant_slug.strip().lower())
        )
        if row is None or row.status != "active" or not row.oidc_issuer:
            raise OidcError("oidc_disabled", "Single sign-on is not set up.")
        doc = await _discovery(row.oidc_issuer)
        verifier = secrets.token_urlsafe(64)
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .decode()
            .rstrip("=")
        )
        state = create_state_token(
            {"v": verifier, "n": str(uuid.uuid4()), "tid": str(row.id)},
            ttl_seconds=settings.oidc_state_ttl,
        )
        params = {
            "response_type": "code",
            "client_id": row.oidc_client_id,
            "redirect_uri": callback_url(row),
            "scope": row.oidc_scope,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        query = "&".join(
            f"{key}={httpx.QueryParams({key: value})[key]}" for key, value in params.items()
        )
        return f"{doc['authorization_endpoint']}?{query}", state
    finally:
        await reset_scope(db)


async def finish_login(
    db: AsyncSession, *, code: str, state: str, stored_state: str | None
) -> User:
    """Validate the callback, exchange the code and return the signed-in user."""
    claims = read_state_token(state) if state else None
    if not stored_state or stored_state != state or not claims or not code:
        raise OidcError("oidc_state", "The sign-in request expired. Try again.")
    tenant_id = claims.get("tid")
    if not tenant_id:
        raise OidcError("oidc_state", "The sign-in request expired. Try again.")
    await set_auth_scope(db)
    row = await db.get(Tenant, uuid.UUID(str(tenant_id)))
    if row is None or row.status != "active":
        raise OidcError("tenant_disabled", "This workspace is disabled.")
    await set_tenant(db, row.id)
    doc = await _discovery(row.oidc_issuer)
    async with httpx_client(timeout=20) as client:
        token_response = await client.post(
            doc["token_endpoint"],
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": callback_url(row),
                "client_id": row.oidc_client_id,
                "client_secret": decrypt_secret(row.oidc_client_secret_encrypted) or "",
                "code_verifier": claims["v"],
            },
        )
        if token_response.status_code >= 400:
            raise OidcError("oidc_token", "The identity provider rejected the code.")
        tokens = token_response.json()
        userinfo_response = await client.get(
            doc["userinfo_endpoint"],
            headers={"Authorization": f"Bearer {tokens['access_token']}"},
        )
        userinfo_response.raise_for_status()
        info = userinfo_response.json()

    email = (info.get("email") or "").lower()
    if not email:
        raise OidcError("oidc_email", "The identity provider returned no email.")
    groups = info.get("groups") or []
    is_admin = bool(row.oidc_admin_group) and row.oidc_admin_group in groups

    user = await db.scalar(
        select(User).where(
            User.tenant_id == row.id, User.external_id == info["sub"]
        )
    )
    if user is None:
        user = await db.scalar(
            select(User).where(
                User.tenant_id == row.id, func.lower(User.email) == email
            )
        )
    if user is None:
        user = User(
            tenant_id=row.id,
            email=email,
            name=info.get("name") or email,
            external_id=info["sub"],
        )
        user.role = "admin" if is_admin else "member"
        db.add(user)
    else:
        user.external_id = info["sub"]
        user.name = user.name or info.get("name") or email
        if is_admin:
            user.role = "admin"
    await db.commit()
    await db.refresh(user)
    return user
