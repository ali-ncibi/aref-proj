from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.rbac import CurrentUser, DbSession
from app.core.security import create_session_token, verify_password
from app.core.tenant import reset_scope, set_auth_scope, set_platform, set_tenant
from app.db.models import Tenant, TenantDomain, User
from app.schemas import GrantSummary, LoginRequest, MeOut, TenantSummary, UserOut
from app.services import oidc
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


def _oidc_error(exc: oidc.OidcError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_code,
        detail={"code": exc.code, "message": exc.message},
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
    except oidc.OidcError as exc:
        raise _oidc_error(exc) from exc
    redirect = RedirectResponse(settings.public_url.rstrip("/") + "/chat")
    _set_session(redirect, user)
    redirect.delete_cookie(STATE_COOKIE, path="/")
    return redirect
