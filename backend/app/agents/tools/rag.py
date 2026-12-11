from __future__ import annotations

from typing import Any

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select

from app.agents.tools.base import ToolContext
from app.db.models import Chunk, Document

RRF_K = 60
POOL = 4
MAX_SEARCHES = 2


class RagArgs(BaseModel):
    query: str = Field(description="The search query.")
    top_k: int = Field(default=6, ge=1, le=20, description="How many passages to return.")


def _scope_filter(scopes: list[tuple]):
    clauses = []
    for knowledge_base_id, category_id in scopes:
        if category_id is None:
            clauses.append(Chunk.knowledge_base_id == knowledge_base_id)
        else:
            clauses.append(
                and_(
                    Chunk.knowledge_base_id == knowledge_base_id,
                    Chunk.category_id == category_id,
                )
            )
    return or_(*clauses) if clauses else None


async def retrieve(ctx: ToolContext, query: str, top_k: int = 6) -> list[dict[str, Any]]:
    """Vector + full-text search, fused with reciprocal rank fusion, inside Postgres."""
    scope = _scope_filter(ctx.scopes)
    if scope is None:
        return []

    vector = await ctx.embed(query)
    pool_size = max(top_k * POOL, 20)
    base_cols = (
        Chunk.id,
        Chunk.document_id,
        Chunk.text,
        Chunk.page,
        Document.title,
    )
    join = """chunk c join document d on d.id = c.document_id"""

    async with ctx.session_factory() as db:
        vec_stmt = (
            select(*base_cols)
            .join(Document, Document.id == Chunk.document_id)
            .where(scope, Document.status == "ready")
            .order_by(Chunk.embedding.cosine_distance(vector))
            .limit(pool_size)
        )
        vec_rows = (await db.execute(vec_stmt)).all()

        tsquery = func.websearch_to_tsquery("simple", query)
        fts_stmt = (
            select(*base_cols)
            .join(Document, Document.id == Chunk.document_id)
            .where(scope, Document.status == "ready", Chunk.tsv.op("@@")(tsquery))
            .order_by(func.ts_rank_cd(Chunk.tsv, tsquery).desc())
            .limit(pool_size)
        )
        fts_rows = (await db.execute(fts_stmt)).all()

    del join
    scores: dict[Any, float] = {}
    rows: dict[Any, Any] = {}
    for rank, row in enumerate(vec_rows):
        rows[row.id] = row
        scores[row.id] = scores.get(row.id, 0.0) + 1.0 / (RRF_K + rank)
    for rank, row in enumerate(fts_rows):
        rows[row.id] = rows.get(row.id, row)
        scores[row.id] = scores.get(row.id, 0.0) + 1.0 / (RRF_K + rank)

    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)[:top_k]
    results = []
    for chunk_id, score in ranked:
        row = rows[chunk_id]
        results.append(
            {
                "chunk_id": row.id,
                "document_id": row.document_id,
                "title": row.title,
                "page": row.page,
                "text": row.text,
                "score": round(score, 5),
            }
        )
    return results


def build_rag_tool(ctx: ToolContext) -> BaseTool:
    async def search(query: str, top_k: int = 6) -> str:
        key = " ".join(query.lower().split())
        cached = ctx.search_cache.get(key)
        if cached is not None:
            return (
                "This exact query was already searched. Do not search again. "
                "Answer from the passages you have, or say that you cannot find it.\n\n" + cached
            )
        if ctx.search_count >= MAX_SEARCHES:
            return (
                "The search limit for this run is reached. Do not call "
                "search_knowledge_base again. Answer from the passages you have, "
                "or say that you cannot find the answer."
            )

        ctx.search_count += 1
        results = await retrieve(ctx, query, top_k)
        if not results:
            text = "No matching passages were found in the knowledge bases for this agent."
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
        description=(
            "Search the knowledge bases attached to this agent. Use it for company facts, "
            "policies and documents. Input is a natural-language query. Each passage starts "
            "with a number in square brackets. Cite that number in your answer for every "
            "passage you used, and cite no other passage. If no passage supports the answer, "
            "say that you cannot find it and cite nothing. Search at most twice per run; "
            "do not repeat the same query."
        ),
        args_schema=RagArgs,
    )
