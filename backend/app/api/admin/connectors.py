from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException
from fastapi.responses import RedirectResponse

from app.api.errors import to_http
from app.core.rbac import AdminUser, DbSession
from app.schemas import ReindexOut
from app.services import connectors as connector_service
from app.services.connector_schemas import (
    ConnectorAppOut,
    ConnectorAppUpdate,
    ConnectorCreate,
    ConnectorOut,
    ConnectorUpdate,
)
from app.services.connectors import ConnectorError

router = APIRouter()


_STATUS = {"not_found": 404, "not_connected": 409}


def _http(exc: ConnectorError) -> HTTPException:
    return to_http(exc, _STATUS)


@router.get("/connector-apps", response_model=list[ConnectorAppOut])
async def list_connector_apps(admin: AdminUser, db: DbSession) -> list[ConnectorAppOut]:
    return await connector_service.list_connector_apps(db)


@router.put("/connector-apps/{kind}", response_model=ConnectorAppOut)
async def save_connector_app(
    kind: str, body: ConnectorAppUpdate, admin: AdminUser, db: DbSession
) -> ConnectorAppOut:
    try:
        return await connector_service.save_connector_app(db, kind, body, admin.email)
    except ConnectorError as exc:
        raise _http(exc) from exc


@router.get("/connectors", response_model=list[ConnectorOut])
async def list_connectors(admin: AdminUser, db: DbSession) -> list[ConnectorOut]:
    return await connector_service.list_connectors(db)


@router.post("/connectors", response_model=ConnectorOut, status_code=201)
async def create_connector(
    body: ConnectorCreate, admin: AdminUser, db: DbSession
) -> ConnectorOut:
    try:
        return await connector_service.create_connector(db, body, admin.email)
    except ConnectorError as exc:
        raise _http(exc) from exc


@router.patch("/connectors/{connector_id}", response_model=ConnectorOut)
async def update_connector(
    connector_id: uuid.UUID, body: ConnectorUpdate, admin: AdminUser, db: DbSession
) -> ConnectorOut:
    try:
        return await connector_service.update_connector(
            db, connector_id, body, admin.email
        )
    except ConnectorError as exc:
        raise _http(exc) from exc


@router.delete("/connectors/{connector_id}", status_code=204)
async def delete_connector(
    connector_id: uuid.UUID,
    admin: AdminUser,
    db: DbSession,
    keep_files: bool = False,
) -> None:
    try:
        await connector_service.delete_connector(db, connector_id, keep_files, admin.email)
    except ConnectorError as exc:
        raise _http(exc) from exc


@router.post("/connectors/{connector_id}/reindex", response_model=ReindexOut)
async def reindex_connector(
    connector_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> ReindexOut:
    try:
        queued = await connector_service.reindex_connector(db, connector_id, admin.email)
    except ConnectorError as exc:
        raise _http(exc) from exc
    return ReindexOut(queued=queued)


@router.post("/connectors/{connector_id}/sync", response_model=ConnectorOut)
async def sync_connector(
    connector_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> ConnectorOut:
    try:
        return await connector_service.start_sync(db, connector_id, admin.email)
    except ConnectorError as exc:
        raise _http(exc) from exc


@router.get("/connectors/{connector_id}/oauth/start")
async def start_drive_oauth(
    connector_id: uuid.UUID,
    admin: AdminUser,
    db: DbSession,
    return_to: str = "",
) -> RedirectResponse:
    try:
        url = await connector_service.start_drive_oauth(
            db, connector_id, admin.email, return_to
        )
    except ConnectorError as exc:
        raise _http(exc) from exc
    return RedirectResponse(url)
