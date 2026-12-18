from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import func, select

from app.agents.graph import close_checkpointer, init_checkpointer
from app.api import router as api_router
from app.core import redis as redis_client
from app.core.config import settings
from app.core.public_cors import PublicCorsMiddleware
from app.core.security import hash_password
from app.core.tenant import reset_scope, set_platform
from app.db.models import Tenant, TenantDomain, User
from app.db.session import dispose_engine, get_sessionmaker
from app.services.demo_seed import seed_demo_default
from app.services.storage import Storage
from app.workers.queue import close_pool

logging.basicConfig(
    level=logging.INFO,
    format='{"time":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","msg":"%(message)s"}',
)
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


async def bootstrap_default_admin() -> None:
    """Create an easy admin account in the default organization on startup."""
    if not settings.default_admin_email or not settings.default_admin_password:
        return
    email = settings.default_admin_email.strip().lower()
    if "@" not in email:
        log.warning("default admin email is not valid: %s", email)
        return
    async with get_sessionmaker()() as db:
        try:
            await set_platform(db)
            tenant = await db.scalar(select(Tenant).where(Tenant.slug == "default"))
            if tenant is None:
                tenant = Tenant(slug="default", name="Default", status="active")
                db.add(tenant)
                await db.flush()
            elif tenant.status != "active":
                tenant.status = "active"
                await db.flush()

            domain = email.rsplit("@", 1)[-1]
            owner = await db.scalar(
                select(TenantDomain).where(TenantDomain.domain == domain)
            )
            if owner is None:
                db.add(TenantDomain(tenant_id=tenant.id, domain=domain))
            elif owner.tenant_id != tenant.id:
                log.warning(
                    "default admin domain %s belongs to another organization", domain
                )

            admin = await db.scalar(
                select(User).where(
                    User.tenant_id == tenant.id,
                    func.lower(User.email) == email,
                )
            )
            if admin is None:
                db.add(
                    User(
                        tenant_id=tenant.id,
                        email=email,
                        name=settings.default_admin_name,
                        role="admin",
                        is_active=True,
                        is_platform_admin=False,
                        password_hash=hash_password(settings.default_admin_password),
                    )
                )
                log.info("created default organization admin %s", email)
            else:
                changed = False
                if admin.role != "admin":
                    admin.role = "admin"
                    changed = True
                if not admin.is_active:
                    admin.is_active = True
                    changed = True
                if changed:
                    log.info("updated default organization admin %s", email)
            await db.commit()
        finally:
            await reset_scope(db)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_checkpointer()
    try:
        await Storage().ensure_bucket()
    except Exception as exc:  # the object store may come up after the API
        log.warning("could not prepare the S3 bucket: %s", exc)
    await bootstrap_admin()
    await bootstrap_default_admin()
    await seed_demo_default()
    yield
    await close_pool()
    await close_checkpointer()
    await redis_client.close()
    await dispose_engine()


app = FastAPI(
    title="Aref",
    version=settings.app_version,
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
    lifespan=lifespan,
)
app.add_middleware(PublicCorsMiddleware)
app.include_router(api_router)
