from __future__ import annotations

from fastapi import APIRouter, Request, Response
from fastapi.responses import RedirectResponse

from app.api.deps import CurrentUser, DbSession, reset_scope
from app.core.config import settings
from app.core.security import create_session_token
from app.schemas import GrantSummary, LoginRequest, MeOut, TenantSummary, UserOut
from app.services.auth import (
    ProfileData,
    finish_oidc_login,
    load_profile,
    login_with_password,
    start_oidc_login,
)

router = APIRouter(tags=["session"])
STATE_COOKIE = settings.oidc_state_cookie
SIGNED_IN_COOKIE = settings.signed_in_cookie


def _me_out(profile: ProfileData) -> MeOut:
    return MeOut(
        user=UserOut.model_validate(profile.user),
        grants=[
            GrantSummary(
                agent_id=agent_id,
                daily_message_limit=grant.daily_message_limit,
                monthly_token_limit=grant.monthly_token_limit,
                expires_at=grant.expires_at,
            )
            for agent_id, grant in profile.grants.items()
        ],
        tenant=(
            TenantSummary(
                id=profile.tenant.id,
                slug=profile.tenant.slug,
                name=profile.tenant.name,
            )
            if profile.tenant
            else None
        ),
        is_platform_admin=profile.is_platform_admin,
    )


def _set_session(response: Response, user) -> None:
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


@router.post("/auth/login", response_model=MeOut)


async def login(body: LoginRequest, response: Response, db: DbSession) -> MeOut:
    try:
        profile = await login_with_password(db, body.email, body.password)
        _set_session(response, profile.user)
        return _me_out(profile)
    finally:
        await reset_scope(db)


@router.post("/auth/logout")


async def logout(response: Response) -> dict:
    response.delete_cookie(settings.session_cookie, path="/")
    response.delete_cookie(SIGNED_IN_COOKIE, path="/")
    return {"ok": True}


@router.get("/me", response_model=MeOut)


async def me(user: CurrentUser, db: DbSession) -> MeOut:
    return _me_out(await load_profile(db, user))


@router.get("/auth/oidc/login")


async def oidc_login(db: DbSession, tenant: str = "") -> RedirectResponse:
    """Start sign-in at the identity provider of one tenant."""
    redirect_url, state = await start_oidc_login(db, tenant)
    redirect = RedirectResponse(redirect_url)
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
    try:
        user = await finish_oidc_login(
            db,
            code=code,
            state=state,
            stored_state=request.cookies.get(STATE_COOKIE),
        )
        redirect = RedirectResponse(settings.public_url.rstrip("/") + "/chat")
        _set_session(redirect, user)
        redirect.delete_cookie(STATE_COOKIE, path="/")
        return redirect
    finally:
        await reset_scope(db)
