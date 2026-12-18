from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse

from app.api.errors import to_http
from app.core.config import settings
from app.core.rbac import CurrentUser, DbSession
from app.core.security import create_session_token
from app.core.tenant import reset_scope
from app.schemas import GrantSummary, LoginRequest, MeOut, TenantSummary, UserOut
from app.services import oidc
from app.services.auth import AuthError, ProfileData, load_profile, login_with_password

router = APIRouter(tags=["session"])
STATE_COOKIE = settings.oidc_state_cookie
# A readable hint so the UI can skip /me when nobody is signed in. Not a credential.
SIGNED_IN_COOKIE = settings.signed_in_cookie

_AUTH_STATUS = {
    "bad_credentials": status.HTTP_401_UNAUTHORIZED,
    "tenant_disabled": status.HTTP_403_FORBIDDEN,
    "inactive": status.HTTP_403_FORBIDDEN,
}
_OIDC_STATUS = {
    "tenant_disabled": status.HTTP_403_FORBIDDEN,
    "oidc_unreachable": status.HTTP_502_BAD_GATEWAY,
    "oidc_token": status.HTTP_502_BAD_GATEWAY,
}


def _auth_error(exc: AuthError) -> HTTPException:
    return to_http(exc, _AUTH_STATUS)


def _oidc_error(exc: oidc.OidcError) -> HTTPException:
    return to_http(exc, _OIDC_STATUS)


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
    except AuthError as exc:
        raise _auth_error(exc) from exc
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
    try:
        redirect_url, state = await oidc.start_login(db, tenant)
    except oidc.OidcError as exc:
        raise _oidc_error(exc) from exc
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
        user = await oidc.finish_login(
            db,
            code=code,
            state=state,
            stored_state=request.cookies.get(STATE_COOKIE),
        )
        redirect = RedirectResponse(settings.public_url.rstrip("/") + "/chat")
        _set_session(redirect, user)
        redirect.delete_cookie(STATE_COOKIE, path="/")
        return redirect
    except oidc.OidcError as exc:
        raise _oidc_error(exc) from exc
    finally:
        await reset_scope(db)
