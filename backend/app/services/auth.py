"""Password sign-in and profile use cases for the session API."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters import oidc
from app.adapters.oidc import OidcError as OidcError
from app.core.errors import DomainError
from app.core.security import verify_password
from app.data.grants import EffectiveGrant, resolve_all
from app.data.models.identity import Tenant, TenantDomain, User
from app.data.tenant import set_auth_scope, set_platform, set_tenant


class AuthError(DomainError):
    """A sign-in or profile use case failed."""

    statuses = {"bad_credentials": 401, "tenant_disabled": 403, "inactive": 403}


@dataclass
class ProfileData:
    """Everything the session API needs to show the signed-in user."""

    user: User
    grants: dict[uuid.UUID, EffectiveGrant]
    tenant: Tenant | None
    is_platform_admin: bool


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


async def _profile(db: AsyncSession, user: User) -> ProfileData:
    grants = await resolve_all(db, user.id)
    tenant = await db.get(Tenant, user.tenant_id) if user.tenant_id else None
    return ProfileData(
        user=user,
        grants=grants,
        tenant=tenant,
        is_platform_admin=user.is_platform_admin,
    )


async def login_with_password(db: AsyncSession, email_input: str, password: str) -> ProfileData:
    """Find the user, check the password and set the DB scope.

    The route resets the request scope after it builds the response from the
    loaded profile.
    """
    email = email_input.strip().lower()
    await set_auth_scope(db)
    tenant = await _tenant_for_email(db, email)
    if tenant is not None:
        if tenant.status != "active":
            raise AuthError("tenant_disabled", "This workspace is disabled.")
        user = await db.scalar(
            select(User).where(User.tenant_id == tenant.id, func.lower(User.email) == email)
        )
    else:
        user = None
    if user is None:
        user = await db.scalar(
            select(User).where(func.lower(User.email) == email, User.is_platform_admin.is_(True))
        )
    if user is None or not verify_password(password, user.password_hash):
        raise AuthError("bad_credentials", "Email or password is not correct.")
    if not user.is_active:
        raise AuthError("inactive", "This account is not active.")
    if user.tenant_id is not None:
        await set_tenant(db, user.tenant_id)
    else:
        await set_platform(db)
    return await _profile(db, user)


async def load_profile(db: AsyncSession, user: User) -> ProfileData:
    """Load the grants and tenant of an already signed-in user."""
    return await _profile(db, user)


async def start_oidc_login(db: AsyncSession, tenant: str) -> tuple[str, str]:
    """Build the identity provider redirect and the state token."""
    return await oidc.start_login(db, tenant)


async def finish_oidc_login(
    db: AsyncSession, *, code: str, state: str, stored_state: str | None
) -> User:
    """Finish sign-in from the identity provider and return the user."""
    return await oidc.finish_login(db, code=code, state=state, stored_state=stored_state)
