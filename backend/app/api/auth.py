from __future__ import annotations

import base64
import hashlib
import secrets
import uuid

import httpx
from fastapi import APIRouter, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.rbac import CurrentUser, DbSession
from app.core.security import (
    create_session_token,
    create_state_token,
    decrypt_secret,
    read_state_token,
    verify_password,
)
from app.core.tenant import reset_scope, set_auth_scope, set_platform, set_tenant
from app.db.models import Tenant, TenantDomain, User
from app.schemas import GrantSummary, LoginRequest, MeOut, TenantSummary, UserOut
from app.services.grants import resolve_all

router = APIRouter(tags=["session"])
STATE_COOKIE = settings.oidc_state_cookie
# A readable hint so the UI can skip /me when nobody is signed in. Not a credential.
SIGNED_IN_COOKIE = settings.signed_in_cookie


def _bad_credentials() -> HTTPException:
    """One answer for every failed sign-in, so no tenant can be guessed."""
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"code": "bad_credentials", "message": "Email or password is not correct."},
    )


async def me_payload(db: AsyncSession, user: User) -> MeOut:
    grants = await resolve_all(db, user.id)
    tenant = await db.get(Tenant, user.tenant_id) if user.tenant_id else None
    return MeOut(
        user=UserOut.model_validate(user),
        grants=[
            GrantSummary(
                agent_id=agent_id,
                daily_message_limit=grant.daily_message_limit,
                monthly_token_limit=grant.monthly_token_limit,
                expires_at=grant.expires_at,
            )
            for agent_id, grant in grants.items()
        ],
        tenant=(
            TenantSummary(id=tenant.id, slug=tenant.slug, name=tenant.name) if tenant else None
        ),
        is_platform_admin=user.is_platform_admin,
    )


def _set_session(response: Response, user: User) -> None:
    max_age = settings.session_ttl_hours * 3600
    token = create_session_token(
        str(user.id),
        user.role,
        str(user.tenant_id) if user.tenant_id else None,
        user.is_platform_admin,
    )
    response.set_cookie(
        settings.session_cookie,
        token,
        max_age=max_age,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )
    response.set_cookie(
        SIGNED_IN_COOKIE,
        "1",
        max_age=max_age,
        httponly=False,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )


async def _tenant_for_email(db: AsyncSession, email: str) -> Tenant | None:
    """The tenant that owns the email domain, if one does."""
    domain = email.rsplit("@", 1)[-1] if "@" in email else ""
    if not domain:
        return None
    return await db.scalar(
        select(Tenant)
        .join(TenantDomain, TenantDomain.tenant_id == Tenant.id)
        .where(TenantDomain.domain == domain)
    )


@router.post("/auth/login", response_model=MeOut)
async def login(body: LoginRequest, response: Response, db: DbSession) -> MeOut:
    email = body.email.strip().lower()
    try:
        await set_auth_scope(db)
        tenant = await _tenant_for_email(db, email)
        if tenant is not None:
            if tenant.status != "active":
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={
                        "code": "tenant_disabled",
                        "message": "This workspace is disabled.",
                    },
                )
            user = await db.scalar(
                select(User).where(User.tenant_id == tenant.id, func.lower(User.email) == email)
            )
        else:
            user = None
        if user is None:
            # A platform admin has no tenant, so it is found on its own.
            user = await db.scalar(
                select(User).where(
                    func.lower(User.email) == email, User.is_platform_admin.is_(True)
                )
            )
        if user is None or not verify_password(body.password, user.password_hash):
            raise _bad_credentials()
        if not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "inactive", "message": "This account is not active."},
            )
        if user.tenant_id is not None:
            await set_tenant(db, user.tenant_id)
        else:
            await set_platform(db)
        _set_session(response, user)
        return await me_payload(db, user)
    finally:
        await reset_scope(db)


@router.post("/auth/logout")
async def logout(response: Response) -> dict:
    response.delete_cookie(settings.session_cookie, path="/")
    response.delete_cookie(SIGNED_IN_COOKIE, path="/")
    return {"ok": True}


@router.get("/me", response_model=MeOut)
async def me(user: CurrentUser, db: DbSession) -> MeOut:
    return await me_payload(db, user)


async def _discovery(issuer: str) -> dict:
    if not issuer:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "oidc_disabled", "message": "Single sign-on is not set up."},
        )
    url = issuer.rstrip("/") + "/.well-known/openid-configuration"
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(url)
            response.raise_for_status()
            return response.json()
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"code": "oidc_unreachable", "message": f"Identity provider error: {exc}"},
        ) from exc


def _callback_url(tenant: Tenant) -> str:
    return tenant.oidc_redirect_url or (
        settings.public_url.rstrip("/") + "/api/auth/oidc/callback"
    )


@router.get("/auth/oidc/login")
async def oidc_login(db: DbSession, tenant: str = "") -> RedirectResponse:
    """Start sign-in at the identity provider of one tenant."""
    try:
        await set_auth_scope(db)
        row = await db.scalar(select(Tenant).where(Tenant.slug == tenant.strip().lower()))
        if row is None or row.status != "active" or not row.oidc_issuer:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"code": "oidc_disabled", "message": "Single sign-on is not set up."},
            )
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
            "redirect_uri": _callback_url(row),
            "scope": row.oidc_scope,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        query = "&".join(
            f"{key}={httpx.QueryParams({key: value})[key]}" for key, value in params.items()
        )
        redirect = RedirectResponse(f"{doc['authorization_endpoint']}?{query}")
        redirect.set_cookie(
            STATE_COOKIE,
            state,
            max_age=settings.oidc_state_ttl,
            httponly=True,
            samesite="lax",
            path="/",
        )
        return redirect
    finally:
        await reset_scope(db)


@router.get("/auth/oidc/callback")
async def oidc_callback(
    request: Request, db: DbSession, code: str = "", state: str = ""
) -> RedirectResponse:
    stored = request.cookies.get(STATE_COOKIE)
    claims = read_state_token(state) if state else None
    if not stored or stored != state or not claims or not code:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "oidc_state", "message": "The sign-in request expired. Try again."},
        )
    try:
        tenant_id = claims.get("tid")
        if not tenant_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"code": "oidc_state", "message": "The sign-in request expired. Try again."},
            )
        await set_auth_scope(db)
        row = await db.get(Tenant, uuid.UUID(str(tenant_id)))
        if row is None or row.status != "active":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "tenant_disabled", "message": "This workspace is disabled."},
            )
        await set_tenant(db, row.id)
        doc = await _discovery(row.oidc_issuer)
        async with httpx.AsyncClient(timeout=20) as client:
            token_response = await client.post(
                doc["token_endpoint"],
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": _callback_url(row),
                    "client_id": row.oidc_client_id,
                    "client_secret": decrypt_secret(row.oidc_client_secret_encrypted) or "",
                    "code_verifier": claims["v"],
                },
            )
            if token_response.status_code >= 400:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail={
                        "code": "oidc_token",
                        "message": "The identity provider rejected the code.",
                    },
                )
            tokens = token_response.json()
            userinfo_response = await client.get(
                doc["userinfo_endpoint"],
                headers={"Authorization": f"Bearer {tokens['access_token']}"},
            )
            userinfo_response.raise_for_status()
            info = userinfo_response.json()

        email = (info.get("email") or "").lower()
        if not email:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": "oidc_email",
                    "message": "The identity provider returned no email.",
                },
            )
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

        redirect = RedirectResponse(settings.public_url.rstrip("/") + "/chat")
        _set_session(redirect, user)
        redirect.delete_cookie(STATE_COOKIE, path="/")
        return redirect
    finally:
        await reset_scope(db)
