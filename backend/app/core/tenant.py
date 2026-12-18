"""Tenant scope for database access.

The app connects as ``aref_app``, a role with no bypass. Every tenant table has
a row-level security policy that compares its ``tenant_id`` with
``app.tenant_id``. The functions here set that value for one request or one job,
so a query that forgets a filter still cannot read another tenant's rows.

Fail closed: with no value set, the policies match no row.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from contextvars import ContextVar
from typing import Any, Protocol

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Tenant
from app.db.session import current_scope, get_sessionmaker, set_scope

_current: ContextVar[uuid.UUID | None] = ContextVar("tenant_id", default=None)

# An empty value matches no tenant and casts to null in the column default.
NO_TENANT = ""


class SessionFactory(Protocol):
    """Callable that opens a scoped async session context manager."""

    def __call__(self) -> AbstractAsyncContextManager[AsyncSession]: ...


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


def scoped_session_factory(tenant_id: uuid.UUID) -> SessionFactory:
    """A session factory that keeps the tenant. For code that opens sessions late."""

    def factory() -> AbstractAsyncContextManager[AsyncSession]:
        return tenant_session(tenant_id)

    return factory


@asynccontextmanager
async def scoped_session(tenant_id: uuid.UUID | None = None) -> AsyncIterator[AsyncSession]:
    """One session with a tenant scope, cleared before the connection returns.

    A job has no request behind it, so it must name its tenant. With no tenant
    and no request scope the platform scope is used, which reads every tenant.
    """
    async with get_sessionmaker()() as db:
        previous_tenant, previous_scope = current_tenant(), current_scope()
        scope = tenant_id or previous_tenant
        if scope is not None:
            await set_tenant(db, scope)
        else:
            await set_platform(db)
        try:
            yield db
        finally:
            await reset_scope(db)
            restore_scope(previous_tenant, previous_scope)


async def open_row_scope(db: AsyncSession, model: Any, row_id: Any) -> Any:
    """Read one row as the platform, then limit the session to its tenant.

    A job knows only an id. The row says which tenant owns the work, and every
    later query in the same session is limited to that tenant.
    """
    await set_platform(db)
    row = await db.get(model, row_id)
    tenant_id = getattr(row, "tenant_id", None) if row is not None else None
    if tenant_id is not None:
        await set_tenant(db, tenant_id)
    return row


async def tenant_ids(db: AsyncSession) -> list[uuid.UUID]:
    """Every active tenant. Leaves the session on the platform scope."""
    await set_platform(db)
    return list(
        await db.scalars(
            select(Tenant.id).where(Tenant.status == "active").order_by(Tenant.created_at)
        )
    )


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
