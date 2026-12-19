"""Startup bootstrap accounts for a new or existing install."""

from __future__ import annotations

import logging

from sqlalchemy import func, select

from app.core.config import settings
from app.core.security import hash_password
from app.data.models.identity import User
from app.data.session import get_sessionmaker
from app.data.tenant import reset_scope, set_platform

log = logging.getLogger("aref")


async def bootstrap_admin() -> None:
    """Create the platform admin of a new install, or promote the one in .env.

    A platform admin belongs to no tenant. On an older install the same email is
    already a tenant user, so that row is promoted and the log says so.
    """
    if not settings.bootstrap_admin_email or not settings.bootstrap_admin_password:
        return
    email = settings.bootstrap_admin_email.lower()
    async with get_sessionmaker()() as db:
        try:
            await set_platform(db)
            existing = await db.scalar(select(User).where(func.lower(User.email) == email))
            if existing is not None:
                if existing.is_platform_admin:
                    return
                if await db.scalar(select(User.id).where(User.is_platform_admin.is_(True))):
                    return
                existing.tenant_id = None
                existing.is_platform_admin = True
                existing.role = "admin"
                await db.commit()
                log.warning("promoted %s to platform admin; it left its tenant", email)
                return
            db.add(
                User(
                    email=email,
                    name="Platform admin",
                    role="admin",
                    is_platform_admin=True,
                    password_hash=hash_password(settings.bootstrap_admin_password),
                )
            )
            await db.commit()
            log.info("created platform admin %s", email)
        finally:
            await reset_scope(db)
