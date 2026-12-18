from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import httpx
from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field

from app.agents.tools.base import ToolContext
from app.core.config import settings
from app.core.security import decrypt_secret
from app.db.models import ProviderConfig
from app.llm.errors import ProviderNotConfigured
from app.llm.vendors import ProviderSnapshot, require_provider_configured

Result = dict[str, str]


class SearchArgs(BaseModel):
    query: str = Field(description="The search query.")
    max_results: int = Field(default=5, ge=1, le=10)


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
    response = await client.get(
        endpoint,
        headers={"Authorization": f"Bearer {api_key}"},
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

    proxy = settings.outbound_proxy or None
    async with httpx.AsyncClient(timeout=20, proxy=proxy) as client:
        return await SEARCHERS[spec.id](
            client, provider.base_url.strip(), api_key, query, max_results
        )


def build_web_search_tool(
    ctx: ToolContext,
    provider: ProviderConfig | ProviderSnapshot | None,
) -> BaseTool:
    async def search(query: str, max_results: int = 5) -> str:
        key = ctx.call_key(
            {"query": " ".join(query.lower().split()), "max_results": max_results}
        )
        cached = ctx.cached_call("web_search", key)
        if cached is not None:
            return cached
        if ctx.cap_reached("web_search", settings.web_search_max_searches):
            return (
                "The web search limit for this run is reached. Do not call web_search "
                "again. Answer from the results you have, or say that you cannot find "
                "the answer."
            )

        ctx.use_call("web_search")
        results = await run_web_search(provider, query, max_results)
        if not results:
            text = "No web results were found."
        else:
            lines = []
            for index, item in enumerate(results, start=1):
                lines.append(
                    f"[{index}] {item['title']} ({item['url']})\n{item['content'][:900]}"
                )
            text = "\n\n".join(lines)
        ctx.save_call("web_search", key, text)
        return text

    return StructuredTool.from_function(
        coroutine=search,
        name="web_search",
        description=(
            "Search the public web. Use it only when the knowledge base has no answer. "
            f"Search at most {settings.web_search_max_searches} times per run; do not "
            "repeat the same query."
        ),
        args_schema=SearchArgs,
    )
