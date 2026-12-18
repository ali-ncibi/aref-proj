"""Connector admin and Google Drive sync use cases."""

from __future__ import annotations

import json
import logging
import secrets
import uuid
from datetime import UTC, datetime
from urllib.parse import urlencode

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import DomainError
from app.core.queue import enqueue_ingest, enqueue_sync
from app.core.redis import get_redis
from app.core.security import decrypt_secret, encrypt_secret
from app.core.tenant import open_row_scope, scoped_session
from app.db.models import Connector, ConnectorApp, Document, KnowledgeBase
from app.services.audit import record
from app.services.connector_schemas import (
    ConnectorAppOut,
    ConnectorAppUpdate,
    ConnectorCreate,
    ConnectorOut,
    ConnectorUpdate,
)
from app.services.documents import (
    delete_document,
    queue_reindex,
    store_document,
    write_document_file,
)
from app.services.drive import (
    DEFAULT_SCOPES,
    DRIVE,
    DriveClient,
    DriveError,
    RemoteEntry,
    account_email,
    authorize_url,
    drive_client,
    exchange_code,
)

log = logging.getLogger(__name__)

__all__ = [
    "ConnectorError",
    "DriveClient",
    "DriveError",
    "RemoteEntry",
    "account_email",
    "authorize_url",
    "complete_drive_oauth",
    "create_connector",
    "delete_connector",
    "drive_client",
    "exchange_code",
    "list_connector_apps",
    "list_connectors",
    "pop_oauth_state",
    "reindex_connector",
    "return_path",
    "save_connector_app",
    "start_drive_oauth",
    "start_sync",
    "sync_connector",
    "update_connector",
]


class ConnectorError(DomainError):
    """A connector use case failed."""


async def sync_connector(connector_id: uuid.UUID, actor_email: str = "") -> None:
    """Copy the remote folder into the knowledge base, then remove deleted files."""
    async with scoped_session() as db:
        connector = await open_row_scope(db, Connector, connector_id)
        if connector is None or not connector.enabled:
            return

        try:
            client = await drive_client(db, connector)
            async with client:
                entries = await client.list_entries(connector.folder_id)
                existing = {
                    row.external_id: row
                    for row in (
                        await db.scalars(
                            select(Document).where(Document.connector_id == connector.id)
                        )
                    ).all()
                    if row.external_id
                }

                seen: set[str] = set()
                changed = 0
                skipped = 0
                for entry in entries:
                    seen.add(entry.external_id)
                    current = existing.get(entry.external_id)
                    if (
                        current is not None
                        and current.remote_version == entry.version
                        and current.status != "failed"
                    ):
                        skipped += 1
                        continue
                    try:
                        content = await client.download(entry)
                    except DriveError as exc:
                        log.warning("could not download %s: %s", entry.filename, exc)
                        if current is not None:
                            current.status = "failed"
                            current.error = str(exc)[:1000]
                        continue
                    if current is None:
                        current = await store_document(
                            db,
                            knowledge_base_id=connector.knowledge_base_id,
                            title=entry.filename,
                            filename=entry.filename,
                            content_type=entry.content_type,
                            data=content,
                            source=connector.kind,
                            enqueue=False,
                        )
                        current.connector_id = connector.id
                        current.external_id = entry.external_id
                        current.remote_version = entry.version
                        await db.commit()
                    else:
                        current.title = entry.filename
                        current.filename = entry.filename
                        current.content_type = entry.content_type
                        current.remote_version = entry.version
                        await write_document_file(db, current, content)
                    await enqueue_ingest(current.id)
                    changed += 1
        except Exception as exc:
            connector.last_error = str(exc)[:1000]
            await record(
                db,
                actor_email,
                "connector.sync_failed",
                connector.name,
                str(exc)[:1000],
            )
            await db.commit()
            log.warning("connector %s failed: %s", connector_id, exc)
            return

        removed = 0
        for external_id, document in existing.items():
            if external_id in seen:
                continue
            await delete_document(db, document)
            removed += 1

        connector.last_sync_at = datetime.now(UTC)
        connector.last_error = None
        connector.last_files_listed = len(entries)
        connector.last_files_copied = changed
        connector.last_files_skipped = skipped
        await record(
            db,
            actor_email,
            "connector.synced",
            connector.name,
            f"{len(entries)} files listed, {changed} updated, {removed} removed.",
        )
        await db.commit()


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


async def _failed_counts(db: AsyncSession, connector_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    """Count the documents of each connector that could not be read."""
    if not connector_ids:
        return {}
    rows = await db.execute(
        select(Document.connector_id, func.count())
        .where(Document.connector_id.in_(connector_ids), Document.status == "failed")
        .group_by(Document.connector_id)
    )
    return {
        connector_id: count
        for connector_id, count in rows.all()
        if connector_id is not None
    }


async def get_app(db: AsyncSession, kind: str = DRIVE) -> ConnectorApp | None:
    return await db.scalar(select(ConnectorApp).where(ConnectorApp.kind == kind))


async def connector_or_404(db: AsyncSession, connector_id: uuid.UUID) -> Connector:
    connector = await db.get(Connector, connector_id)
    if connector is None:
        raise ConnectorError("not_found", "Connector not found.")
    return connector


async def list_connector_apps(db: AsyncSession) -> list[ConnectorAppOut]:
    return [_app_out(await get_app(db))]


async def save_connector_app(
    db: AsyncSession, kind: str, body: ConnectorAppUpdate, actor_email: str
) -> ConnectorAppOut:
    if kind != DRIVE:
        raise ConnectorError("not_found", "Unknown connector kind.")
    app = await get_app(db)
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
    await record(db, actor_email, "connector_app.saved", "Google Drive", "; ".join(changes))
    await db.commit()
    await db.refresh(app)
    return _app_out(app)


async def list_connectors(db: AsyncSession) -> list[ConnectorOut]:
    rows = (await db.scalars(select(Connector).order_by(Connector.created_at))).all()
    failed = await _failed_counts(db, [row.id for row in rows])
    return [_out(row, failed.get(row.id, 0)) for row in rows]


async def create_connector(
    db: AsyncSession, body: ConnectorCreate, actor_email: str
) -> ConnectorOut:
    kb = await db.get(KnowledgeBase, body.knowledge_base_id)
    if kb is None:
        raise ConnectorError("not_found", "Knowledge base not found.")
    connector = Connector(
        knowledge_base_id=kb.id,
        kind=body.kind,
        name=body.name.strip() or "Google Drive",
        folder_id=body.folder_id.strip(),
    )
    db.add(connector)
    await record(
        db, actor_email, "connector.created", connector.name, f"Folder: {connector.folder_id}"
    )
    await db.commit()
    await db.refresh(connector)
    return _out(connector)


async def update_connector(
    db: AsyncSession, connector_id: uuid.UUID, body: ConnectorUpdate, actor_email: str
) -> ConnectorOut:
    connector = await connector_or_404(db, connector_id)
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
            db, actor_email, "connector.updated", connector.name, "; ".join(changes)
        )
    await db.commit()
    await db.refresh(connector)
    return _out(connector)


async def delete_connector(
    db: AsyncSession, connector_id: uuid.UUID, keep_files: bool, actor_email: str
) -> None:
    connector = await connector_or_404(db, connector_id)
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
        actor_email,
        "connector.deleted",
        connector.name,
        f"{removed} documents removed." if not keep_files else "Documents kept.",
    )
    await db.commit()


async def reindex_connector(
    db: AsyncSession, connector_id: uuid.UUID, actor_email: str
) -> int:
    """Re-parse every document that this connector copied, with the current parser."""
    connector = await connector_or_404(db, connector_id)
    documents = list(
        (
            await db.scalars(select(Document).where(Document.connector_id == connector.id))
        ).all()
    )
    await record(
        db,
        actor_email,
        "connector.reindex",
        connector.name,
        f"{len(documents)} documents queued.",
    )
    return await queue_reindex(db, documents)


async def start_sync(
    db: AsyncSession, connector_id: uuid.UUID, actor_email: str
) -> ConnectorOut:
    connector = await connector_or_404(db, connector_id)
    if not connector.refresh_token_encrypted:
        raise ConnectorError("not_connected", "Connect the Drive account before you sync.")
    await enqueue_sync(connector.id, actor_email)
    await record(db, actor_email, "connector.sync_started", connector.name)
    await db.commit()
    failed = await _failed_counts(db, [connector.id])
    return _out(connector, failed.get(connector.id, 0))


def return_path(value: str) -> str:
    """Accept only a page of this admin app as the place to go back to."""
    path = value.strip()
    if not path.startswith("/admin/") or path.startswith("//") or "\\" in path:
        return "/admin/connectors"
    return path


async def start_drive_oauth(
    db: AsyncSession,
    connector_id: uuid.UUID,
    admin_email: str,
    return_to: str = "",
) -> str:
    connector = await connector_or_404(db, connector_id)
    app = await get_app(db)
    path = return_path(return_to)
    target = f"{settings.public_url.rstrip('/')}{path}"
    if app is None or not app.enabled or not app.client_id or not decrypt_secret(
        app.client_secret_encrypted
    ):
        return f"{target}?{urlencode({'error': 'not_configured'})}"
    state = secrets.token_urlsafe(32)
    await get_redis().set(
        f"drive:oauth:{state}",
        json.dumps(
            {"connector_id": str(connector.id), "email": admin_email, "return_to": path}
        ),
        ex=settings.connector_state_ttl,
    )
    return authorize_url(app.client_id, callback_url(app), app.scopes or DEFAULT_SCOPES, state)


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


def _target(path: str = "/admin/connectors", **params: str) -> str:
    base = f"{settings.public_url.rstrip('/')}{path}"
    return f"{base}?{urlencode(params)}" if params else base


async def complete_drive_oauth(
    db: AsyncSession, *, code: str = "", state: str = "", error: str = ""
) -> str:
    """Finish the OAuth callback and return the admin page URL to redirect to."""
    if error:
        return _target(error="denied")
    pairing = await pop_oauth_state(state)
    if pairing is None:
        return _target(error="state")
    connector_id, actor_email, path = pairing
    connector = await db.get(Connector, connector_id)
    app = await get_app(db)
    secret = decrypt_secret(app.client_secret_encrypted) if app else None
    if connector is None or app is None or not secret:
        return _target(path, error="not_configured")
    if not code:
        return _target(path, error="denied")

    try:
        token = await exchange_code(app.client_id, secret, callback_url(app), code)
        refresh_token = str(token.get("refresh_token") or "")
        if not refresh_token:
            raise DriveError(
                "Google did not send a refresh token. Remove the app access in your "
                "Google account, then connect again."
            )
        email = await account_email(str(token.get("access_token") or ""))
    except DriveError as exc:
        return _target(path, error=str(exc)[:200])

    connector.refresh_token_encrypted = encrypt_secret(refresh_token)
    connector.account_email = email
    connector.last_error = None
    await record(
        db,
        actor_email,
        "connector.connected",
        connector.name,
        f"Account: {email or 'unknown'}",
    )
    await db.commit()
    return _target(path, connected="1")
