"""Agent tool wrapper for the web search provider."""

from __future__ import annotations

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field

from app.adapters.llm.vendors import ProviderSnapshot
from app.adapters.llm.web_search import run_web_search
from app.agents.prompts import (
    web_search_empty_message,
    web_search_limit_message,
    web_search_tool_description,
)
from app.agents.tools.base import ToolContext
from app.core.config import settings
from app.data.models import ProviderConfig


class SearchArgs(BaseModel):
    query: str = Field(description="The search query.")
    max_results: int = Field(default=5, ge=1, le=10)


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
            return web_search_limit_message()

        ctx.use_call("web_search")
        results = await run_web_search(provider, query, max_results)
        if not results:
            text = web_search_empty_message()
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
        description=web_search_tool_description(),
        args_schema=SearchArgs,
    )
