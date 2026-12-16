"""Rules for public API keys: origins and the per-minute rate limit."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlsplit

from app.core.redis import get_redis

MAX_ORIGINS = 50


def normalize_origin(raw: str) -> str:
    """Return one browser origin as scheme://host[:port], or raise ValueError.

    Origins have no path, query, fragment or sign-in data. The default port is
    dropped so https://example.com and https://example.com:443 match.
    """
    value = raw.strip()
    if not value or len(value) > 300 or any(ch.isspace() for ch in value):
        raise ValueError(raw)
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError as exc:
        raise ValueError(raw) from exc
    if (
        parts.scheme.lower() not in ("http", "https")
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or parts.path not in ("", "/")
        or parts.query
        or parts.fragment
    ):
        raise ValueError(raw)
    scheme = parts.scheme.lower()
    host = parts.hostname.lower()
    if ":" in host:
        host = f"[{host}]"
    default_port = 443 if scheme == "https" else 80
    netloc = host if port in (None, default_port) else f"{host}:{port}"
    return f"{scheme}://{netloc}"


def clean_origins(values: list[str]) -> list[str]:
    """Normalize a list of origins, drop repeats, and keep their order."""
    out: list[str] = []
    for raw in values:
        try:
            origin = normalize_origin(raw)
        except ValueError as exc:
            raise ValueError(
                f"'{raw}' is not a valid origin. Use a full origin such as https://example.com."
            ) from exc
        if origin not in out:
            out.append(origin)
    if len(out) > MAX_ORIGINS:
        raise ValueError(f"Use at most {MAX_ORIGINS} origins.")
    return out


def origin_allowed(allowed_origins: list[str], origin: str | None) -> bool:
    """Server calls have no Origin and pass. Browsers must match a listed origin.

    An empty list allows any site. Use it for server-to-server keys or a widget
    that may be placed on any domain.
    """
    if not origin or not allowed_origins:
        return True
    try:
        origin = normalize_origin(origin)
    except ValueError:
        return False
    return origin in allowed_origins


@dataclass
class RateLimitState:
    limit: int
    remaining: int
    reset: int
    allowed: bool

    def headers(self) -> dict[str, str]:
        return {
            "X-RateLimit-Limit": str(self.limit),
            "X-RateLimit-Remaining": str(self.remaining),
            "X-RateLimit-Reset": str(self.reset),
        }

    def retry_after(self) -> int:
        return max(1, self.reset - int(datetime.now(UTC).timestamp()))


async def check_rate_limit(key) -> RateLimitState:
    """Count one request in the current minute for this key."""
    limit = int(key.rate_limit_per_minute)
    reset = int(datetime.now(UTC).timestamp()) // 60 * 60 + 60
    count = 1
    try:
        redis = get_redis()
        name = f"ratelimit:{key.tenant_id}:pub:{key.id}:{reset // 60}"
        count = int(await redis.incr(name))
        if count == 1:
            await redis.expire(name, 120)
    except Exception:
        # Redis is a fast path. A short outage must not stop the public API.
        remaining = max(0, limit - 1)
        return RateLimitState(limit=limit, remaining=remaining, reset=reset, allowed=True)
    remaining = max(0, limit - count)
    return RateLimitState(limit=limit, remaining=remaining, reset=reset, allowed=count <= limit)

