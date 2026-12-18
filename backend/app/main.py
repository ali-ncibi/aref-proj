from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import router as api_router
from app.core import redis as redis_client
from app.core.config import settings
from app.core.public_cors import PublicCorsMiddleware
from app.core.queue import close_pool
from app.db.session import dispose_engine
from app.services.bootstrap import bootstrap_admin, bootstrap_default_admin
from app.services.demo_seed import seed_demo_default
from app.services.storage import Storage
from app.services.threads import start_checkpoints, stop_checkpoints

logging.basicConfig(
    level=logging.INFO,
    format='{"time":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","msg":"%(message)s"}',
)
log = logging.getLogger("aref")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await start_checkpoints()
    try:
        await Storage().ensure_bucket()
    except Exception as exc:  # the object store may come up after the API
        log.warning("could not prepare the S3 bucket: %s", exc)
    await bootstrap_admin()
    await bootstrap_default_admin()
    await seed_demo_default()
    yield
    await close_pool()
    await stop_checkpoints()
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
