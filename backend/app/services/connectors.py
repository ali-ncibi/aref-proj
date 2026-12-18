"""Google Drive connectors: OAuth, Drive client and sync use cases."""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import PurePosixPath
from urllib.parse import urlencode

import httpx
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.queue import enqueue_ingest, enqueue_sync
from app.core.redis import get_redis
from app.core.security import decrypt_secret, encrypt_secret
from app.core.tenant import open_row_scope, scoped_session
from app.db.models import Chunk, Connector, ConnectorApp, Document, KnowledgeBase
from app.ingestion.parsers import HTML_SUFFIXES, TEXT_SUFFIXES
from app.schemas import (
    ConnectorAppOut,
    ConnectorAppUpdate,
    ConnectorCreate,
    ConnectorOut,
    ConnectorUpdate,
    ReindexOut,
)
from app.services.audit import record
from app.services.documents import queue_reindex
from app.services.storage import Storage, document_key

log = logging.getLogger(__name__)

DRIVE = "drive"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
FILES_URL = "https://www.googleapis.com/drive/v3/files"
DEFAULT_SCOPES = "openid email https://www.googleapis.com/auth/drive.readonly"
FOLDER_MIME = "application/vnd.google-apps.folder"
EXPORT_MIME = {
    "application/vnd.google-apps.document": ("application/pdf", ".pdf"),
    "application/vnd.google-apps.spreadsheet": ("text/csv", ".csv"),
    "application/vnd.google-apps.presentation": ("application/pdf", ".pdf"),
    "application/vnd.google-apps.drawing": ("application/pdf", ".pdf"),
}
SUPPORTED_SUFFIXES = {".pdf", ".docx"} | TEXT_SUFFIXES | HTML_SUFFIXES


class ConnectorError(Exception):
    """A connector use case failed with an HTTP-shaped error."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


class DriveError(Exception):
    """A Drive call failed. The message is safe to show to an admin."""


@dataclass
class RemoteEntry:
    """One file in the remote folder, without its bytes."""

    external_id: str
    filename: str
    content_type: str
    version: str
    export_mime: str = ""


def authorize_url(client_id: str, redirect_uri: str, scopes: str, state: str) -> str:
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": scopes or DEFAULT_SCOPES,
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state,
    }
    return f"{AUTH_URL}?{httpx.QueryParams(params)}"


async def exchange_code(
    client_id: str, client_secret: str, redirect_uri: str, code: str
) -> dict:
    async with httpx.AsyncClient(timeout=settings.drive_timeout) as client:
        response = await client.post(
            TOKEN_URL,
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "code": code,
                "grant_type": "authorization_code",
            },
        )
    if response.status_code != 200:
        raise DriveError(f"Google rejected the sign-in: {response.text[:300]}")
    return response.json()


async def refresh_access_token(
    client_id: str, client_secret: str, refresh_token: str
) -> str:
    async with httpx.AsyncClient(timeout=settings.drive_timeout) as client:
        response = await client.post(
            TOKEN_URL,
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )
    if response.status_code != 200:
        raise DriveError(
            "Google refused the stored token. Connect the Drive account again."
        )
    return response.json()["access_token"]


async def account_email(access_token: str) -> str:
    async with httpx.AsyncClient(timeout=settings.drive_timeout) as client:
        response = await client.get(
            USERINFO_URL, headers={"Authorization": f"Bearer {access_token}"}
        )
    if response.status_code != 200:
        return ""
    return str(response.json().get("email") or "")


class DriveClient:
    """List and download the files of one connected account."""

    def __init__(self, client_id: str, client_secret: str, refresh_token: str) -> None:
        self.client_id = client_id
        self.client_secret = client_secret
        self.refresh_token = refresh_token
        self._token = ""
        self._http: httpx.AsyncClient | None = None

    async def __aenter__(self) -> DriveClient:
        self._token = await refresh_access_token(
            self.client_id, self.client_secret, self.refresh_token
        )
        self._http = httpx.AsyncClient(
            timeout=settings.drive_timeout, headers={"Authorization": f"Bearer {self._token}"}
        )
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    async def _get(self, url: str, params: dict[str, str]) -> httpx.Response:
        assert self._http is not None
        response = await self._http.get(url, params=params)
        if response.status_code == 401:
            raise DriveError("Google refused the stored token. Connect the Drive account again.")
        if response.status_code == 403:
            raise DriveError("Google denied access to this folder. Check the sharing.")
        if response.status_code >= 400:
            raise DriveError(f"Drive returned {response.status_code}: {response.text[:200]}")
        return response

    async def _children(self, folder_id: str) -> list[dict]:
        """Every file and folder directly inside one folder, with paging."""
        items: list[dict] = []
        token = ""
        while True:
            params = {
                "q": f"'{folder_id}' in parents and trashed = false",
                "fields": (
                    "nextPageToken,files(id,name,mimeType,modifiedTime,md5Checksum,size)"
                ),
                "pageSize": "1000",
                "supportsAllDrives": "true",
                "includeItemsFromAllDrives": "true",
            }
            if token:
                params["pageToken"] = token
            body = (await self._get(FILES_URL, params)).json()
            items.extend(body.get("files") or [])
            token = body.get("nextPageToken") or ""
            if not token:
                return items

    async def list_entries(self, folder_id: str) -> list[RemoteEntry]:
        """Walk the folder tree and return the files we can parse."""
        entries: list[RemoteEntry] = []
        pending = [folder_id or "root"]
        visited: set[str] = set()
        while (
            pending
            and len(visited) < settings.drive_max_folders
            and len(entries) < settings.drive_max_files
        ):
            current = pending.pop(0)
            if current in visited:
                continue
            visited.add(current)
            for item in await self._children(current):
                mime = str(item.get("mimeType") or "")
                name = str(item.get("name") or "untitled")
                if mime == FOLDER_MIME:
                    pending.append(str(item["id"]))
                    continue
                if mime == "application/vnd.google-apps.shortcut":
                    continue
                export_mime, suffix = EXPORT_MIME.get(mime, ("", ""))
                if not export_mime:
                    suffix = PurePosixPath(name).suffix.lower()
                    if suffix not in SUPPORTED_SUFFIXES:
                        continue
                    export_mime = ""
                size = int(item.get("size") or 0)
                if not export_mime and size > settings.max_upload_bytes:
                    log.info("skipping %s: larger than the upload limit", name)
                    continue
                checksum = str(item.get("md5Checksum") or "export")
                entries.append(
                    RemoteEntry(
                        external_id=str(item["id"]),
                        filename=f"{name}{suffix}",
                        content_type=mime if not export_mime else export_mime,
                        version=f"{item.get('modifiedTime') or ''}:{checksum}",
                        export_mime=export_mime,
                    )
                )
        return entries

    async def download(self, entry: RemoteEntry) -> bytes:
        if entry.export_mime:
            response = await self._get(
                f"{FILES_URL}/{entry.external_id}/export",
                {"mimeType": entry.export_mime},
            )
        else:
            response = await self._get(f"{FILES_URL}/{entry.external_id}", {"alt": "media"})
        if len(response.content) > settings.max_upload_bytes:
            raise DriveError(f"{entry.filename} is larger than the upload limit.")
        return response.content


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


async def drive_client(db: AsyncSession, connector: Connector) -> DriveClient:
    """Build the Drive client from the admin app settings and the connector token."""
    app = await db.scalar(select(ConnectorApp).where(ConnectorApp.kind == connector.kind))
    secret = decrypt_secret(app.client_secret_encrypted) if app else None
    if app is None or not app.enabled or not app.client_id or not secret:
        raise DriveError("Set the Google Drive app in Admin, then connect the account.")
    token = decrypt_secret(connector.refresh_token_encrypted)
    if not token:
        raise DriveError("Connect the Drive account before you sync.")
    return DriveClient(app.client_id, secret, token)


async def delete_document(db: AsyncSession, document: Document) -> None:
    """Remove a document, its chunks and its stored bytes."""
    storage = Storage()
    if document.s3_key:
        try:
            await storage.delete(document.s3_key)
        except Exception:
            log.warning("could not delete %s from storage", document.s3_key)
    await db.execute(delete(Chunk).where(Chunk.document_id == document.id))
    await db.delete(document)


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

                storage = Storage()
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
                        current = Document(
                            knowledge_base_id=connector.knowledge_base_id,
                            connector_id=connector.id,
                            title=entry.filename,
                            filename=entry.filename,
                            content_type=entry.content_type,
                            s3_key="",
                            source=connector.kind,
                            external_id=entry.external_id,
                        )
                        db.add(current)
                        await db.flush()
                    current.title = entry.filename
                    current.filename = entry.filename
                    current.content_type = entry.content_type
                    current.content_hash = content_hash(content)
                    current.remote_version = entry.version
                    current.size_bytes = len(content)
                    current.s3_key = document_key(current.id, entry.filename)
                    current.status = "pending"
                    current.error = None
                    await storage.put_bytes(
                        current.s3_key, content, current.content_type
                    )
                    await db.commit()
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
    return {connector_id: count for connector_id, count in rows.all()}


async def get_app(db: AsyncSession, kind: str = DRIVE) -> ConnectorApp | None:
    return await db.scalar(select(ConnectorApp).where(ConnectorApp.kind == kind))


async def connector_or_404(db: AsyncSession, connector_id: uuid.UUID) -> Connector:
    connector = await db.get(Connector, connector_id)
    if connector is None:
        raise ConnectorError(404, "not_found", "Connector not found.")
    return connector


async def list_connector_apps(db: AsyncSession) -> list[ConnectorAppOut]:
    return [_app_out(await get_app(db))]


async def save_connector_app(
    db: AsyncSession, kind: str, body: ConnectorAppUpdate, actor_email: str
) -> ConnectorAppOut:
    if kind != DRIVE:
        raise ConnectorError(404, "not_found", "Unknown connector kind.")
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
        raise ConnectorError(404, "not_found", "Knowledge base not found.")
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
) -> ReindexOut:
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
    return ReindexOut(queued=await queue_reindex(db, documents))


async def start_sync(
    db: AsyncSession, connector_id: uuid.UUID, actor_email: str
) -> ConnectorOut:
    connector = await connector_or_404(db, connector_id)
    if not connector.refresh_token_encrypted:
        raise ConnectorError(409, "not_connected", "Connect the Drive account before you sync.")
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
