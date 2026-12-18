"""Outbound HTTP client policy: timeout, proxy and custom CA bundle."""

from __future__ import annotations

import httpx

from app.core.config import settings


def httpx_client(timeout: float | None = None) -> httpx.AsyncClient:
    """Create an async client that honors OUTBOUND_PROXY and CA_BUNDLE."""
    return httpx.AsyncClient(
        timeout=timeout,
        proxy=settings.outbound_proxy or None,
        verify=settings.ca_bundle or True,
    )


__all__ = ["httpx_client"]
