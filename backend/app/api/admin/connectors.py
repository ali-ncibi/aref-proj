from __future__ import annotations

import uuid

from fastapi import APIRouter
from fastapi.responses import RedirectResponse

from app.api.deps import AdminUser, DbSession
from app.schemas import (
    ConnectorAppOut,
    ConnectorAppUpdate,
    ConnectorCreate,
    ConnectorOut,
    ConnectorUpdate,
    ReindexOut,
)
from app.services import connectors as connector_service

router = APIRouter(prefix="/connectors")


@router.get("/app", response_model=ConnectorAppOut)
async def get_connector_app(admin: AdminUser, db: DbSession) -> ConnectorAppOut:
    return await connector_service.get_connector_app(db)


@router.put("/app", response_model=ConnectorAppOut)
async def save_connector_app(
    body: ConnectorAppUpdate, admin: AdminUser, db: DbSession
) -> ConnectorAppOut:
    return await connector_service.save_connector_app(db, body, admin.email)


@router.get("", response_model=list[ConnectorOut])
async def list_connectors(admin: AdminUser, db: DbSession) -> list[ConnectorOut]:
    return await connector_service.list_connectors(db)


@router.post("", response_model=ConnectorOut, status_code=201)
async def create_connector(
    body: ConnectorCreate, admin: AdminUser, db: DbSession
) -> ConnectorOut:
    return await connector_service.create_connector(db, body, admin.email)


@router.patch("/{connector_id}", response_model=ConnectorOut)


async def update_connector(
    connector_id: uuid.UUID, body: ConnectorUpdate, admin: AdminUser, db: DbSession
) -> ConnectorOut:
    return await connector_service.update_connector(
        db, connector_id, body, admin.email
    )


@router.delete("/{connector_id}", status_code=204)
async def delete_connector(
    connector_id: uuid.UUID,
    admin: AdminUser,
    db: DbSession,
    keep_files: bool = False,
) -> None:
    await connector_service.delete_connector(db, connector_id, keep_files, admin.email)


@router.post("/{connector_id}/reindex", response_model=ReindexOut)
async def reindex_connector(
    connector_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> ReindexOut:
    queued = await connector_service.reindex_connector(db, connector_id, admin.email)
    return ReindexOut(queued=queued)


@router.post("/{connector_id}/sync", response_model=ConnectorOut)
async def sync_connector(
    connector_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> ConnectorOut:
    return await connector_service.start_sync(db, connector_id, admin.email)


@router.get("/{connector_id}/oauth/start")
async def start_drive_oauth(
    connector_id: uuid.UUID,
    admin: AdminUser,
    db: DbSession,
    return_to: str = "",
) -> RedirectResponse:
    url = await connector_service.start_drive_oauth(
        db, connector_id, admin.email, return_to
    )
    return RedirectResponse(url)
