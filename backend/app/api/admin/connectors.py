from __future__ import annotations

import json
import secrets
import uuid
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select

from app.core.config import settings
from app.core.rbac import AdminUser, DbSession
from app.core.redis import get_redis
from app.core.security import decrypt_secret, encrypt_secret
from app.db.models import Connector, ConnectorApp, Document, KnowledgeBase
from app.ingestion.connectors import delete_document
from app.ingestion.drive import DEFAULT_SCOPES, authorize_url
from app.schemas import (
    ConnectorAppOut,
    ConnectorAppUpdate,
    ConnectorCreate,
    ConnectorOut,
    ConnectorUpdate,
    ReindexOut,
)
from app.services.audit import record
from app.services.ingestion import queue_reindex
from app.workers.queue import enqueue_sync

router = APIRouter()
DRIVE = "drive"


def callback_url(app: ConnectorApp | None) -> str:
    if app is not None and app.redirect_url:
        return app.redirect_url
    return f"{settings.public_url.rstrip('/')}/api/connectors/oauth/callback"


def _app_out(app: ConnectorApp | None) -> ConnectorAppOut:
    if app is None:
        return ConnectorAppOut(
            kind=DRIVE,
            client_id="",
            has_client_secret=False,
            scopes=DEFAULT_SCOPES,
            redirect_url=callback_url(None),
            enabled=True,
        )
    return ConnectorAppOut(
        kind=app.kind,
        client_id=app.client_id,
        has_client_secret=bool(app.client_secret_encrypted),
        scopes=app.scopes or DEFAULT_SCOPES,
        redirect_url=callback_url(app),
        enabled=app.enabled,
    )


def _out(connector: Connector, files_failed: int = 0) -> ConnectorOut:
    return ConnectorOut(
        id=connector.id,
        knowledge_base_id=connector.knowledge_base_id,
        kind=connector.kind,
        name=connector.name,
        folder_id=connector.folder_id,
        account_email=connector.account_email,
        enabled=connector.enabled,
        has_credentials=bool(connector.refresh_token_encrypted),
        last_sync_at=connector.last_sync_at,
        last_error=connector.last_error,
        files_listed=connector.last_files_listed,
        files_copied=connector.last_files_copied,
        files_skipped=connector.last_files_skipped,
        files_failed=files_failed,
    )


async def _failed_counts(db, connector_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    """Count the documents of each connector that could not be read."""
    if not connector_ids:
        return {}
    rows = await db.execute(
        select(Document.connector_id, func.count())
        .where(Document.connector_id.in_(connector_ids), Document.status == "failed")
        .group_by(Document.connector_id)
    )
    return {connector_id: count for connector_id, count in rows.all()}


async def _app(db, kind: str = DRIVE) -> ConnectorApp | None:
    return await db.scalar(select(ConnectorApp).where(ConnectorApp.kind == kind))


async def _connector_or_404(db, connector_id: uuid.UUID) -> Connector:
    connector = await db.get(Connector, connector_id)
    if connector is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Connector not found."},
        )
    return connector


@router.get("/connector-apps", response_model=list[ConnectorAppOut])
async def list_connector_apps(admin: AdminUser, db: DbSession) -> list[ConnectorAppOut]:
    return [_app_out(await _app(db))]


@router.put("/connector-apps/{kind}", response_model=ConnectorAppOut)
async def save_connector_app(
    kind: str, body: ConnectorAppUpdate, admin: AdminUser, db: DbSession
) -> ConnectorAppOut:
    if kind != DRIVE:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Unknown connector kind."},
        )
    app = await _app(db)
    if app is None:
        app = ConnectorApp(kind=DRIVE, scopes=DEFAULT_SCOPES)
        db.add(app)
    changes = []
    if body.client_id.strip() != app.client_id:
        changes.append("client id changed")
    if body.client_secret:
        changes.append("secret replaced")
    elif body.client_secret == "":
        changes.append("secret cleared")
    if body.enabled != app.enabled:
        changes.append("enabled" if body.enabled else "disabled")
    app.client_id = body.client_id.strip()
    if body.client_secret is not None:
        app.client_secret_encrypted = (
            encrypt_secret(body.client_secret) if body.client_secret else None
        )
    app.redirect_url = body.redirect_url.strip()
    app.enabled = body.enabled
    await record(db, admin.email, "connector_app.saved", "Google Drive", "; ".join(changes))
    await db.commit()
    await db.refresh(app)
    return _app_out(app)


@router.get("/connectors", response_model=list[ConnectorOut])
async def list_connectors(admin: AdminUser, db: DbSession) -> list[ConnectorOut]:
    rows = (await db.scalars(select(Connector).order_by(Connector.created_at))).all()
    failed = await _failed_counts(db, [row.id for row in rows])
    return [_out(row, failed.get(row.id, 0)) for row in rows]


@router.post("/connectors", response_model=ConnectorOut, status_code=201)
async def create_connector(
    body: ConnectorCreate, admin: AdminUser, db: DbSession
) -> ConnectorOut:
    kb = await db.get(KnowledgeBase, body.knowledge_base_id)
    if kb is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Knowledge base not found."},
        )
    connector = Connector(
        knowledge_base_id=kb.id,
        kind=body.kind,
        name=body.name.strip() or "Google Drive",
        folder_id=body.folder_id.strip(),
    )
    db.add(connector)
    await record(
        db, admin.email, "connector.created", connector.name, f"Folder: {connector.folder_id}"
    )
    await db.commit()
    await db.refresh(connector)
    return _out(connector)


@router.patch("/connectors/{connector_id}", response_model=ConnectorOut)
async def update_connector(
    connector_id: uuid.UUID, body: ConnectorUpdate, admin: AdminUser, db: DbSession
) -> ConnectorOut:
    connector = await _connector_or_404(db, connector_id)
    changes: list[str] = []
    if body.name is not None and body.name.strip() != connector.name:
        changes.append(f"name: {connector.name} -> {body.name.strip()}")
        connector.name = body.name.strip() or connector.name
    if body.folder_id is not None and body.folder_id.strip() != connector.folder_id:
        changes.append(f"folder: {connector.folder_id} -> {body.folder_id.strip()}")
        connector.folder_id = body.folder_id.strip()
        connector.last_error = None
    if body.enabled is not None and body.enabled != connector.enabled:
        changes.append("enabled" if body.enabled else "disabled")
        connector.enabled = body.enabled
    if changes:
        await record(
            db, admin.email, "connector.updated", connector.name, "; ".join(changes)
        )
    await db.commit()
    await db.refresh(connector)
    return _out(connector)


@router.delete("/connectors/{connector_id}", status_code=204)
async def delete_connector(
    connector_id: uuid.UUID,
    admin: AdminUser,
    db: DbSession,
    keep_files: bool = False,
) -> None:
    connector = await _connector_or_404(db, connector_id)
    removed = 0
    if not keep_files:
        documents = (
            await db.scalars(select(Document).where(Document.connector_id == connector.id))
        ).all()
        for document in documents:
            await delete_document(db, document)
            removed += 1
    await db.delete(connector)
    await record(
        db,
        admin.email,
        "connector.deleted",
        connector.name,
        f"{removed} documents removed."
        if not keep_files
        else "Documents kept.",
    )
    await db.commit()


@router.post("/connectors/{connector_id}/reindex", response_model=ReindexOut)
async def reindex_connector(
    connector_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> ReindexOut:
    """Re-parse every document that this connector copied, with the current parser."""
    connector = await _connector_or_404(db, connector_id)
    documents = list(
        (
            await db.scalars(select(Document).where(Document.connector_id == connector.id))
        ).all()
    )
    await record(
        db,
        admin.email,
        "connector.reindex",
        connector.name,
        f"{len(documents)} documents queued.",
    )
    return ReindexOut(queued=await queue_reindex(db, documents))


@router.post("/connectors/{connector_id}/sync", response_model=ConnectorOut)
async def sync_connector(
    connector_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> ConnectorOut:
    connector = await _connector_or_404(db, connector_id)
    if not connector.refresh_token_encrypted:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "not_connected",
                "message": "Connect the Drive account before you sync.",
            },
        )
    await enqueue_sync(connector.id, admin.email)
    await record(db, admin.email, "connector.sync_started", connector.name)
    await db.commit()
    failed = await _failed_counts(db, [connector.id])
    return _out(connector, failed.get(connector.id, 0))


def return_path(value: str) -> str:
    """Accept only a page of this admin app as the place to go back to."""
    path = value.strip()
    if not path.startswith("/admin/") or path.startswith("//") or "\\" in path:
        return "/admin/connectors"
    return path


@router.get("/connectors/{connector_id}/oauth/start")
async def start_drive_oauth(
    connector_id: uuid.UUID,
    admin: AdminUser,
    db: DbSession,
    return_to: str = "",
) -> RedirectResponse:
    connector = await _connector_or_404(db, connector_id)
    app = await _app(db)
    path = return_path(return_to)
    target = f"{settings.public_url.rstrip('/')}{path}"
    if app is None or not app.enabled or not app.client_id or not decrypt_secret(
        app.client_secret_encrypted
    ):
        return RedirectResponse(f"{target}?{urlencode({'error': 'not_configured'})}")
    state = secrets.token_urlsafe(32)
    await get_redis().set(
        f"drive:oauth:{state}",
        json.dumps(
            {"connector_id": str(connector.id), "email": admin.email, "return_to": path}
        ),
        ex=settings.connector_state_ttl,
    )
    return RedirectResponse(
        authorize_url(
            app.client_id, callback_url(app), app.scopes or DEFAULT_SCOPES, state
        )
    )


async def pop_oauth_state(state: str) -> tuple[uuid.UUID, str, str] | None:
    """Return the connector, admin and return page of a sign-in, or None."""
    if not state:
        return None
    key = f"drive:oauth:{state}"
    raw = await get_redis().getdel(key)
    if not raw:
        return None
    try:
        data = json.loads(raw)
        return (
            uuid.UUID(str(data["connector_id"])),
            str(data.get("email") or ""),
            return_path(str(data.get("return_to") or "")),
        )
    except (ValueError, KeyError, TypeError):
        return None
