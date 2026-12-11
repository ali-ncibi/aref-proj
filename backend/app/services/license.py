from __future__ import annotations

import json
from datetime import UTC, datetime

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.models import License


class LicenseError(Exception):
    pass


def _payload_bytes(body: dict) -> bytes:
    return json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")


def verify(raw: str) -> tuple[dict, bool]:
    """Check the Ed25519 signature of the license file. Returns (body, verified)."""
    try:
        body = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise LicenseError("The license file is not valid JSON.") from exc
    if not isinstance(body, dict):
        raise LicenseError("The license file must be a JSON object.")

    signature = body.pop("signature", None)
    if not settings.license_public_key:
        raise LicenseError("No license public key is configured on this instance.")
    if not signature:
        raise LicenseError("The license file has no signature.")

    try:
        key = serialization.load_pem_public_key(settings.license_public_key.encode("utf-8"))
    except Exception as exc:
        raise LicenseError("The configured license public key is not valid.") from exc
    if not isinstance(key, Ed25519PublicKey):
        raise LicenseError("The license public key must be Ed25519.")

    try:
        key.verify(bytes.fromhex(signature), _payload_bytes(body))
        verified = True
    except (InvalidSignature, ValueError):
        verified = False
    return body, verified


async def store(db: AsyncSession, raw: str) -> License:
    body, verified = verify(raw)
    expires_at = body.get("expires_at")
    row = await db.get(License, 1) or License(id=1)
    row.company = str(body.get("company", ""))
    row.expires_at = datetime.fromisoformat(expires_at) if expires_at else None
    row.seats = body.get("seats")
    row.features = body.get("features") or {}
    row.verified = verified
    row.verified_at = datetime.now(UTC)
    row.raw = raw
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


async def current(db: AsyncSession) -> License | None:
    return await db.get(License, 1)


def is_active(row: License | None) -> bool:
    if row is None or not row.verified:
        return False
    if row.expires_at is None:
        return True
    expires = row.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=UTC)
    return expires > datetime.now(UTC)
