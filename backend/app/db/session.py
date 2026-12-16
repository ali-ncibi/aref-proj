from __future__ import annotations

from collections.abc import AsyncIterator
from contextvars import ContextVar

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import Session

from app.core.config import settings

_engine: AsyncEngine | None = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None

# The tenant scope, so every transaction of a connection repeats it. A pooled
# connection can come back without the setting the last request put on it.
_scope: ContextVar[tuple[str, str, str]] = ContextVar("db_scope", default=("", "off", "off"))

_SETTINGS = (("app.tenant_id", 0), ("app.platform", 1), ("app.auth", 2))


def set_scope(tenant_id: str, platform: str, auth: str) -> None:
    _scope.set((tenant_id, platform, auth))


def current_scope() -> tuple[str, str, str]:
    return _scope.get()


def _apply_scope(connection: object) -> None:
    values = _scope.get()
    statement = text("SELECT set_config(:name, :value, false)")
    for name, index in _SETTINGS:
        connection.execute(  # type: ignore[attr-defined]
            statement, {"name": name, "value": values[index]}
        )


_watched = False


def _watch_sessions() -> None:
    """Repeat the tenant scope at the start of every session transaction."""
    global _watched
    if _watched:
        return
    _watched = True

    @event.listens_for(Session, "after_begin")
    def _on_begin(session: object, transaction: object, connection: object) -> None:
        _apply_scope(connection)


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        _engine = create_async_engine(settings.database_url, pool_pre_ping=True, pool_size=10)
    return _engine


def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    global _sessionmaker
    if _sessionmaker is None:
        _sessionmaker = async_sessionmaker(get_engine(), expire_on_commit=False)
        _watch_sessions()
    return _sessionmaker


async def get_db() -> AsyncIterator[AsyncSession]:
    async with get_sessionmaker()() as session:
        yield session


async def dispose_engine() -> None:
    global _engine, _sessionmaker
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _sessionmaker = None
