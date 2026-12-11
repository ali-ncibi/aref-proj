from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import httpx
from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field

from app.core.config import settings
from app.core.security import decrypt_secret
from app.db.models import ProviderConfig

SEARCH_FORMATS = ("tavily", "brave", "searxng", "serper")

DEFAULT_ENDPOINTS = {
    "tavily": "https://api.tavily.com/search",
    "brave": "https://api.search.brave.com/res/v1/web/search",
    "searxng": "",
    "serper": "https://google.serper.dev/search",
}

Result = dict[str, str]


class SearchArgs(BaseModel):
    query: str = Field(description="The search query.")
    max_results: int = Field(default=5, ge=1, le=10)


def search_format(provider: ProviderConfig) -> str:
    return str(provider.extra.get("format") or "tavily")


def _endpoint(provider: ProviderConfig, fmt: str) -> str:
    return str(provider.extra.get("endpoint") or DEFAULT_ENDPOINTS.get(fmt) or "")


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
    client: httpx.AsyncClient, endpoint: str, api_key: str, query: str, max_results: int
) -> list[Result]:
    response = await client.post(
        endpoint,
        headers={"Authorization": f"Bearer {api_key}"},
        json={"query": query, "max_results": max_results, "search_depth": "basic"},
    )
    response.raise_for_status()
    return _parse_tavily(response.json())


async def _search_brave(
    client: httpx.AsyncClient, endpoint: str, api_key: str, query: str, max_results: int
) -> list[Result]:
    response = await client.get(
        endpoint,
        headers={"Accept": "application/json", "X-Subscription-Token": api_key},
        params={"q": query, "count": max_results},
    )
    response.raise_for_status()
    return _parse_brave(response.json())


async def _search_searxng(
    client: httpx.AsyncClient, endpoint: str, api_key: str, query: str, max_results: int
) -> list[Result]:
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    response = await client.get(
        endpoint,
        headers=headers,
        params={"q": query, "format": "json"},
    )
    response.raise_for_status()
    return _parse_searxng(response.json())[:max_results]


async def _search_serper(
    client: httpx.AsyncClient, endpoint: str, api_key: str, query: str, max_results: int
) -> list[Result]:
    response = await client.post(
        endpoint,
        headers={"X-API-KEY": api_key, "content-type": "application/json"},
        json={"q": query, "num": max_results},
    )
    response.raise_for_status()
    return _parse_serper(response.json())


async def run_web_search(
    provider: ProviderConfig, query: str, max_results: int = 5
) -> list[Result]:
    """Call the provider in its configured format and return normalised hits."""
    fmt = search_format(provider)
    if fmt not in SEARCH_FORMATS:
        raise RuntimeError(f"Unknown search format '{fmt}'.")
    endpoint = _endpoint(provider, fmt)
    if not endpoint:
        raise RuntimeError("This search format needs an endpoint, for example a SearXNG URL.")

    api_key = decrypt_secret(provider.api_key_encrypted) or ""
    if fmt != "searxng" and not api_key:
        raise RuntimeError("This search provider has no API key.")

    proxy = settings.outbound_proxy or None
    async with httpx.AsyncClient(timeout=20, proxy=proxy) as client:
        if fmt == "tavily":
            return await _search_tavily(client, endpoint, api_key, query, max_results)
        if fmt == "brave":
            return await _search_brave(client, endpoint, api_key, query, max_results)
        if fmt == "serper":
            return await _search_serper(client, endpoint, api_key, query, max_results)
        return await _search_searxng(client, endpoint, api_key, query, max_results)


def build_web_search_tool(provider: ProviderConfig) -> BaseTool:
    async def search(query: str, max_results: int = 5) -> str:
        results = await run_web_search(provider, query, max_results)
        if not results:
            return "No web results were found."
        lines = []
        for index, item in enumerate(results, start=1):
            lines.append(
                f"[{index}] {item['title']} ({item['url']})\n{item['content'][:900]}"
            )
        return "\n\n".join(lines)

    return StructuredTool.from_function(
        coroutine=search,
        name="web_search",
        description="Search the public web. Use it only when the knowledge base has no answer.",
        args_schema=SearchArgs,
    )
