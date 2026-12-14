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
    read_state_token,
    verify_password,
)
from app.db.models import User
from app.schemas import GrantSummary, LoginRequest, MeOut, UserOut
from app.services.grants import resolve_all

router = APIRouter(tags=["session"])
STATE_COOKIE = settings.oidc_state_cookie
# A readable hint so the UI can skip /me when nobody is signed in. Not a credential.
SIGNED_IN_COOKIE = settings.signed_in_cookie


async def me_payload(db: AsyncSession, user: User) -> MeOut:
    grants = await resolve_all(db, user.id)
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
    )


def _set_session(response: Response, user: User) -> None:
    max_age = settings.session_ttl_hours * 3600
    response.set_cookie(
        settings.session_cookie,
        create_session_token(str(user.id), user.role),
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


@router.post("/auth/login", response_model=MeOut)
async def login(body: LoginRequest, response: Response, db: DbSession) -> MeOut:
    user = await db.scalar(select(User).where(func.lower(User.email) == body.email.lower()))
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "bad_credentials", "message": "Email or password is not correct."},
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "inactive", "message": "This account is not active."},
        )
    _set_session(response, user)
    return await me_payload(db, user)


@router.post("/auth/logout")
async def logout(response: Response) -> dict:
    response.delete_cookie(settings.session_cookie, path="/")
    response.delete_cookie(SIGNED_IN_COOKIE, path="/")
    return {"ok": True}


@router.get("/me", response_model=MeOut)
async def me(user: CurrentUser, db: DbSession) -> MeOut:
    return await me_payload(db, user)


async def _discovery() -> dict:
    if not settings.oidc_issuer:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "oidc_disabled", "message": "SSO is not configured."},
        )
    url = settings.oidc_issuer.rstrip("/") + "/.well-known/openid-configuration"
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


@router.get("/auth/oidc/login")
async def oidc_login() -> RedirectResponse:
    doc = await _discovery()
    verifier = secrets.token_urlsafe(64)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    )
    state = create_state_token(
        {"v": verifier, "n": str(uuid.uuid4())}, ttl_seconds=settings.oidc_state_ttl
    )
    params = {
        "response_type": "code",
        "client_id": settings.oidc_client_id,
        "redirect_uri": settings.oidc_redirect_url,
        "scope": settings.oidc_scope,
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
    doc = await _discovery()
    async with httpx.AsyncClient(timeout=20) as client:
        token_response = await client.post(
            doc["token_endpoint"],
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": settings.oidc_redirect_url,
                "client_id": settings.oidc_client_id,
                "client_secret": settings.oidc_client_secret,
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
            detail={"code": "oidc_email", "message": "The identity provider returned no email."},
        )
    groups = info.get("groups") or []
    is_admin = settings.oidc_admin_group in groups

    user = await db.scalar(select(User).where(User.external_id == info["sub"]))
    if user is None:
        user = await db.scalar(select(User).where(func.lower(User.email) == email))
    if user is None:
        user = User(email=email, name=info.get("name") or email, external_id=info["sub"])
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
