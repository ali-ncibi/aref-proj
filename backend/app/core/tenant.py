"""Tenant scope for database access.

The app connects as ``aref_app``, a role with no bypass. Every tenant table has
a row-level security policy that compares its ``tenant_id`` with
``app.tenant_id``. The functions here set that value for one request or one job,
so a query that forgets a filter still cannot read another tenant's rows.

Fail closed: with no value set, the policies match no row.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import current_scope, get_sessionmaker, set_scope

_current: ContextVar[uuid.UUID | None] = ContextVar("tenant_id", default=None)

# An empty value matches no tenant and casts to null in the column default.
NO_TENANT = ""


def current_tenant() -> uuid.UUID | None:
    """The tenant of the current request or job, if one is set."""
    return _current.get()


def restore_scope(tenant_id: uuid.UUID | None, scope: tuple[str, str, str]) -> None:
    """Put back the scope of an outer request or job after a nested session."""
    _current.set(tenant_id)
    set_scope(*scope)


async def set_tenant(db: AsyncSession, tenant_id: uuid.UUID) -> None:
    """Limit this session to one tenant until it is reset."""
    set_scope(str(tenant_id), "off", "off")
    await db.execute(text("SELECT set_config('app.auth', 'off', false)"))
    await db.execute(text("SELECT set_config('app.platform', 'off', false)"))
    await db.execute(
        text("SELECT set_config('app.tenant_id', :tid, false)"), {"tid": str(tenant_id)}
    )
    _current.set(tenant_id)


async def set_platform(db: AsyncSession) -> None:
    """Let a platform job read every tenant. Use it only after a platform check."""
    set_scope(NO_TENANT, "on", "off")
    await db.execute(text("SELECT set_config('app.auth', 'off', false)"))
    await db.execute(text("SELECT set_config('app.tenant_id', :tid, false)"), {"tid": NO_TENANT})
    await db.execute(text("SELECT set_config('app.platform', 'on', false)"))
    _current.set(None)


async def set_auth_scope(db: AsyncSession) -> None:
    """Open the user and tenant tables only, to find who is signing in."""
    set_scope(NO_TENANT, "off", "on")
    await db.execute(text("SELECT set_config('app.tenant_id', :tid, false)"), {"tid": NO_TENANT})
    await db.execute(text("SELECT set_config('app.platform', 'off', false)"))
    await db.execute(text("SELECT set_config('app.auth', 'on', false)"))
    _current.set(None)


@asynccontextmanager
async def tenant_session(tenant_id: uuid.UUID) -> AsyncIterator[AsyncSession]:
    """A session of its own, with one tenant set. For background work."""
    async with get_sessionmaker()() as session:
        previous_tenant, previous_scope = current_tenant(), current_scope()
        await set_tenant(session, tenant_id)
        try:
            yield session
        finally:
            await reset_scope(session)
            restore_scope(previous_tenant, previous_scope)


def scoped_session_factory(tenant_id: uuid.UUID) -> Callable[[], object]:
    """A session factory that keeps the tenant. For code that opens sessions late."""

    def factory() -> object:
        return tenant_session(tenant_id)

    return factory


async def reset_scope(db: AsyncSession) -> None:
    """Clear every setting before the connection goes back to the pool."""
    _current.set(None)
    set_scope(NO_TENANT, "off", "off")
    try:
        await db.rollback()
    except Exception:
        pass
    try:
        await db.execute(text("RESET ALL"))
        await db.commit()
    except Exception:
        pass
