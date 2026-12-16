from __future__ import annotations

import base64
import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from cryptography.fernet import Fernet, InvalidToken
from pwdlib import PasswordHash

from app.core.config import settings

password_hash = PasswordHash.recommended()

_ALGORITHM = "HS256"


def hash_password(raw: str) -> str:
    return password_hash.hash(raw)


def verify_password(raw: str, hashed: str | None) -> bool:
    if not hashed:
        return False
    try:
        return password_hash.verify(raw, hashed)
    except Exception:
        return False


def _fernet() -> Fernet:
    digest = hashlib.sha256(settings.encryption_key.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(value: str) -> str:
    return _fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_secret(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return _fernet().decrypt(value.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        return None


def create_session_token(
    user_id: str, role: str, tenant_id: str | None = None, platform: bool = False
) -> str:
    """Sign a session. ``tid`` is the tenant, ``pf`` marks a platform admin."""
    now = datetime.now(UTC)
    payload = {
        "sub": user_id,
        "role": role,
        "tid": tenant_id,
        "pf": platform,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=settings.session_ttl_hours)).timestamp()),
    }
    return jwt.encode(payload, settings.secret_key, algorithm=_ALGORITHM)


def decode_session_token(token: str) -> dict[str, Any] | None:
    try:
        return jwt.decode(token, settings.secret_key, algorithms=[_ALGORITHM])
    except jwt.PyJWTError:
        return None


def hash_api_key(key: str) -> str:
    """Store only a one-way digest of a public API key."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def generate_api_key() -> tuple[str, str, str]:
    """Return the key once, its readable prefix, and its stored hash."""
    key = settings.public_key_prefix + secrets.token_urlsafe(32)
    prefix = key[: len(settings.public_key_prefix) + 8]
    return key, prefix, hash_api_key(key)


def create_state_token(payload: dict[str, Any], ttl_seconds: int = 600) -> str:
    now = datetime.now(UTC)
    body = {**payload, "exp": int((now + timedelta(seconds=ttl_seconds)).timestamp())}
    return jwt.encode(body, settings.secret_key, algorithm=_ALGORITHM)


def read_state_token(token: str) -> dict[str, Any] | None:
    return decode_session_token(token)
