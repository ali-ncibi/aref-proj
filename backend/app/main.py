from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import select

from app.agents.graph import close_checkpointer, init_checkpointer
from app.api import router as api_router
from app.core import redis as redis_client
from app.core.config import settings
from app.core.security import hash_password
from app.db.models import ProviderConfig, User
from app.db.session import dispose_engine, get_sessionmaker
from app.services.storage import Storage
from app.workers.queue import close_pool

logging.basicConfig(
    level=logging.INFO,
    format='{"time":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","msg":"%(message)s"}',
)
log = logging.getLogger("aref")


async def bootstrap_admin() -> None:
    if not settings.bootstrap_admin_email or not settings.bootstrap_admin_password:
        return
    async with get_sessionmaker()() as db:
        existing = await db.scalar(
            select(User).where(User.email == settings.bootstrap_admin_email.lower())
        )
        if existing is not None:
            return
        db.add(
            User(
                email=settings.bootstrap_admin_email.lower(),
                name="Bootstrap admin",
                role="admin",
                password_hash=hash_password(settings.bootstrap_admin_password),
            )
        )
        await db.commit()
        log.info("created bootstrap admin %s", settings.bootstrap_admin_email)


async def bootstrap_search_provider() -> None:
    """Give a fresh install a working default search provider."""
    async with get_sessionmaker()() as db:
        existing = await db.scalar(select(ProviderConfig.id).where(ProviderConfig.kind == "search"))
        if existing is not None:
            return
        db.add(
            ProviderConfig(
                kind="search",
                name="SearXNG",
                is_default=True,
                extra={"format": "searxng", "endpoint": settings.searxng_endpoint},
            )
        )
        await db.commit()
        log.info("created default SearXNG search provider")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_checkpointer()
    try:
        await Storage().ensure_bucket()
    except Exception as exc:  # the object store may come up after the API
        log.warning("could not prepare the S3 bucket: %s", exc)
    await bootstrap_admin()
    try:
        await bootstrap_search_provider()
    except Exception as exc:  # a fresh install must still start if this fails
        log.warning("could not create the default search provider: %s", exc)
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
app.include_router(api_router)
