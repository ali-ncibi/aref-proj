"""Web search vendor adapters through the shared provider transport."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

from app.core.config import settings
from app.core.security import decrypt_secret
from app.db.models import ProviderConfig
from app.llm.errors import ProviderNotConfigured
from app.llm.http import ProviderHttpError, provider_client, request_json
from app.llm.vendors import ProviderSnapshot, require_provider_configured

Result = dict[str, str]


def _row(title: Any, url: Any, content: Any) -> Result:
    return {
        "title": str(title or "Untitled"),
        "url": str(url or ""),
        "content": str(content or ""),
    }


def _dicts(rows: Any) -> list[dict[str, Any]]:
    return [row for row in rows or [] if isinstance(row, dict)]


def _is_web_url(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def _parse_tavily(payload: dict[str, Any]) -> list[Result]:
    return [
        _row(item.get("title"), item.get("url"), item.get("content"))
        for item in _dicts(payload.get("results"))
    ]


def _parse_brave(payload: dict[str, Any]) -> list[Result]:
    web = payload.get("web") or {}
    rows = web.get("results") if isinstance(web, dict) else None
    return [
        _row(item.get("title"), item.get("url"), item.get("description"))
        for item in _dicts(rows)
    ]


def _parse_searxng(payload: dict[str, Any]) -> list[Result]:
    rows = [
        _row(item.get("title"), item.get("url"), item.get("content"))
        for item in _dicts(payload.get("results"))
    ]
    # Some engines return redirect paths without a host ("http:///go/v1/...").
    return [row for row in rows if _is_web_url(row["url"])]


def _parse_serper(payload: dict[str, Any]) -> list[Result]:
    return [
        _row(item.get("title"), item.get("link"), item.get("snippet"))
        for item in _dicts(payload.get("organic"))
    ]


async def _search_tavily(
    client: Any, endpoint: str, api_key: str, query: str, max_results: int
) -> list[Result]:
    payload = await request_json(
        client,
        "POST",
        endpoint,
        headers={"Authorization": f"Bearer {api_key}"},
        json={"query": query, "max_results": max_results, "search_depth": "basic"},
        attempts=max(1, settings.llm_max_retries + 1),
    )
    return _parse_tavily(payload)


async def _search_brave(
    client: Any, endpoint: str, api_key: str, query: str, max_results: int
) -> list[Result]:
    payload = await request_json(
        client,
        "GET",
        endpoint,
        headers={"Accept": "application/json", "X-Subscription-Token": api_key},
        params={"q": query, "count": max_results},
        attempts=max(1, settings.llm_max_retries + 1),
    )
    return _parse_brave(payload)


async def _search_searxng(
    client: Any, endpoint: str, api_key: str, query: str, max_results: int
) -> list[Result]:
    payload = await request_json(
        client,
        "GET",
        endpoint,
        headers={"Authorization": f"Bearer {api_key}"},
        params={"q": query, "format": "json"},
        attempts=max(1, settings.llm_max_retries + 1),
    )
    return _parse_searxng(payload)[:max_results]


async def _search_serper(
    client: Any, endpoint: str, api_key: str, query: str, max_results: int
) -> list[Result]:
    payload = await request_json(
        client,
        "POST",
        endpoint,
        headers={"X-API-KEY": api_key, "content-type": "application/json"},
        json={"q": query, "num": max_results},
        attempts=max(1, settings.llm_max_retries + 1),
    )
    return _parse_serper(payload)


SEARCHERS = {
    "tavily": _search_tavily,
    "brave": _search_brave,
    "searxng": _search_searxng,
    "serper": _search_serper,
}


async def run_web_search(
    provider: ProviderConfig | ProviderSnapshot | None, query: str, max_results: int = 5
) -> list[Result]:
    """Call the configured vendor and return normalised hits."""
    spec = require_provider_configured(provider, "web_search")
    assert provider is not None
    api_key = decrypt_secret(provider.api_key_encrypted) or ""
    if not api_key:
        raise ProviderNotConfigured(
            "The web search provider API key could not be read. "
            "Ask an admin to save it again in Admin \u2192 Providers."
        )
    try:
        async with provider_client(20) as client:
            return await SEARCHERS[spec.id](
                client, provider.base_url.strip(), api_key, query, max_results
            )
    except ProviderHttpError as exc:
        raise RuntimeError(f"web search {exc.message}") from exc
