from __future__ import annotations

import hashlib
import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decrypt_secret
from app.core.tenant import reset_scope, set_platform, set_tenant
from app.db.models import Chunk, Connector, ConnectorApp, Document
from app.db.session import get_sessionmaker
from app.ingestion.drive import DriveClient, DriveError
from app.services.audit import record
from app.services.storage import Storage, document_key

log = logging.getLogger(__name__)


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
    async with get_sessionmaker()() as db:
        try:
            # No tenant is known yet, so the platform scope finds the connector.
            await set_platform(db)
            connector = await db.get(Connector, connector_id)
            if connector is None or not connector.enabled:
                return
            await set_tenant(db, connector.tenant_id)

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
                        from app.workers.queue import enqueue_ingest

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
        finally:
            await reset_scope(db)
