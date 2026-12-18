"""Google Drive OAuth and HTTP client used by the connector service."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import PurePosixPath

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.http import httpx_client
from app.adapters.ingestion.formats import is_supported_suffix
from app.core.config import settings
from app.core.security import decrypt_secret
from app.data.models import Connector, ConnectorApp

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
    async with httpx_client(timeout=settings.drive_timeout) as client:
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
    async with httpx_client(timeout=settings.drive_timeout) as client:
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
    async with httpx_client(timeout=settings.drive_timeout) as client:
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
        self._http = httpx_client(timeout=settings.drive_timeout)
        self._http.headers["Authorization"] = f"Bearer {self._token}"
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
                    if not is_supported_suffix(suffix):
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
