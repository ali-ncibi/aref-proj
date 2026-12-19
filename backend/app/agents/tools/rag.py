"""The knowledge base search tool offered to the model."""

from __future__ import annotations

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field

from app.adapters.llm.vendors import ProviderSnapshot
from app.agents import retrieval
from app.agents.prompts import (
    rag_empty_message,
    rag_limit_message,
    rag_repeat_message,
    rag_tool_description,
)
from app.agents.tools.base import ToolContext
from app.core.config import settings
from app.data.models.providers import ProviderConfig


class RagArgs(BaseModel):
    query: str = Field(description="The search query.")
    top_k: int = Field(
        default=settings.rag_default_top_k,
        ge=1,
        le=20,
        description=(
            "How many ranked passages to return. The chunks next to each hit on the same "
            "page are included too."
        ),
    )


def build_rag_tool(
    ctx: ToolContext, reranker: ProviderConfig | ProviderSnapshot | None = None
) -> BaseTool:
    async def search(query: str, top_k: int = settings.rag_default_top_k) -> str:
        key = " ".join(query.lower().split())
        cached = ctx.search_cache.get(key)
        if cached is not None:
            return rag_repeat_message() + cached
        if ctx.search_count >= settings.rag_max_searches:
            return rag_limit_message()

        ctx.search_count += 1
        results = await retrieval.retrieve(ctx, query, top_k, reranker)
        if not results:
            text = rag_empty_message()
        else:
            numbers = ctx.add_candidates(results)
            lines = []
            for number, item in zip(numbers, results, strict=True):
                page = f", page {item['page']}" if item["page"] else ""
                lines.append(f"[{number}] {item['title']}{page}\n{item['text']}")
            text = "\n\n".join(lines)
        ctx.search_cache[key] = text
        return text

    return StructuredTool.from_function(
        coroutine=search,
        name="search_knowledge_base",
        description=rag_tool_description(),
        args_schema=RagArgs,
    )
