from __future__ import annotations

import re
from typing import Any

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select
from sqlalchemy import text as sql_text

from app.agents.tools.base import ToolContext
from app.core.config import settings
from app.db.models import Chunk, Document, ProviderConfig
from app.llm.rerank import rerank
from app.llm.vendors import ProviderSnapshot, require_provider_configured

_WORD = re.compile(r"\w+(?:-\w+)*", re.UNICODE)

# The `simple` text config has no stop words, so remove them here. Keep English
# and French filler words: the corpus is mixed.
STOP_WORDS = frozenset(
    """
    a about above after again against all am an and any are as at be because been before
    being below between both but by can could did do does doing down during each few for
    from further had has have having he her here hers herself him himself his how i if in
    into is it its itself just me more most my myself no nor not now of off on once only or
    other our ours ourselves out over own same she should so some such than that the their
    theirs them themselves then there these they this those through to too under until up
    very was we were what when where which while who whom why will with would you your
    yours yourself yourselves
    au aux avec ce ces dans de des du elle en est et eux il je la le les leur lui ma mais me
    meme mes moi mon ne nos notre nous on ou par pas pour qu que qui sa se ses son sur ta te
    tes toi ton tu un une vos votre vous
    c d j l m n s t y
    many much tell give show find need want please help explain describe
    """.split()
)


_TITLE_TOKEN = re.compile(r"[a-z0-9]+")
_TITLE_YEAR = re.compile(r"(?:19|20)\d{2}|\d{4}q[1-4]")
_TITLE_NOISE = frozenset(
    {
        "10k",
        "10q",
        "8k",
        "annual",
        "report",
        "earnings",
        "dated",
        "quarter",
        "quarterly",
        "fiscal",
        "fy",
        "q1",
        "q2",
        "q3",
        "q4",
        "pdf",
        "doc",
        "docx",
        "txt",
        "policy",
        "handbook",
        "guide",
        "manual",
        "procedure",
        "plan",
        "document",
        "file",
    }
)
# Chunks on one page sit next to each other in the file. Include one chunk
# before and after each search hit so split tables keep their rows and totals.
NEIGHBOR_RADIUS = 1


def _company_key(title: str) -> str:
    """The company name at the start of a document title, without separators."""
    stem = re.sub(r"\.[a-z0-9]{1,5}$", "", (title or "").strip().lower())
    head: list[str] = []
    for token in _TITLE_TOKEN.findall(stem):
        if _TITLE_YEAR.fullmatch(token) or token in _TITLE_NOISE:
            break
        head.append(token)
    while len(head) > 1 and head[-1] in _TITLE_NOISE:
        head.pop()
    return "".join(head)


def _names_company(query: str, title: str) -> bool:
    """True when the query names the company at the start of a document title."""
    key = _company_key(title)
    if not key:
        return False
    tokens = _TITLE_TOKEN.findall(query.lower())
    if not tokens:
        return False
    if len(key) <= 3:
        return key in tokens
    return key in "".join(tokens)


def _bm25_query(query: str) -> str | None:
    """Turn a question into the term string that pg_textsearch matches with OR.

    BM25 ranks the rare words high on its own, so keep the words that carry the
    meaning and drop the filler. The `|||` operator treats a space as OR.
    """
    terms: list[str] = []
    seen: set[str] = set()
    for token in _WORD.findall(query):
        # The index keeps the hyphen with the part after it: "GRN-617" becomes
        # 'grn' and '-617'. Keep the whole code so the query builds the same
        # lexemes, then add the parts for documents that write it without a
        # hyphen ("whole-bean" in the index, "whole bean" in the question).
        parts = token.split("-") if "-" in token else [token]
        for raw in [token.lower(), *parts] if len(parts) > 1 else parts:
            term = raw.lower()
            if term in seen or term in STOP_WORDS:
                continue
            # Keep 2-letter upper-case tokens: HR, IT, EU and similar names.
            if len(term) < 3 and not (len(term) == 2 and raw.isupper()):
                continue
            seen.add(term)
            terms.append(term)
            if len(terms) >= settings.rag_max_terms:
                return " ".join(terms)
    return " ".join(terms) if terms else None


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


async def _same_page_neighbors(ctx: ToolContext, rows: list[Any]) -> dict[Any, list[Any]]:
    """Return the chunks next to each hit on the same page, nearest first."""
    clauses = []
    for row in rows:
        if row.page is None:
            continue
        wanted = [
            row.chunk_index + delta
            for delta in range(-NEIGHBOR_RADIUS, NEIGHBOR_RADIUS + 1)
            if delta != 0
        ]
        if wanted:
            clauses.append(
                and_(
                    Chunk.document_id == row.document_id,
                    Chunk.page == row.page,
                    Chunk.chunk_index.in_(wanted),
                )
            )
    if not clauses:
        return {}

    async with ctx.session_factory() as db:
        found = (
            await db.execute(
                select(
                    Chunk.id,
                    Chunk.document_id,
                    Chunk.chunk_index,
                    Chunk.text,
                    Chunk.page,
                    Chunk.boxes,
                    Document.title,
                )
                .join(Document, Document.id == Chunk.document_id)
                .where(Document.status == "ready", or_(*clauses))
            )
        ).all()

    by_key = {(row.document_id, row.page, row.chunk_index): row for row in found}
    neighbors: dict[Any, list[Any]] = {}
    # Read the next chunk first: a table continuation follows its heading.
    offsets = sorted(
        [delta for delta in range(-NEIGHBOR_RADIUS, NEIGHBOR_RADIUS + 1) if delta != 0],
        key=lambda delta: (abs(delta), delta < 0),
    )
    for row in rows:
        if row.page is None:
            continue
        near = []
        for delta in offsets:
            match = by_key.get((row.document_id, row.page, row.chunk_index + delta))
            if match is not None:
                near.append(match)
        neighbors[row.id] = near
    return neighbors


def _rerank_document(row: Any) -> str:
    """Give the reranker the document title and page with each chunk."""
    page = f", page {row.page}" if row.page else ""
    header = f"{row.title or ''}{page}".strip()
    return f"{header}\n{row.text}" if header else str(row.text)


async def retrieve(
    ctx: ToolContext,
    query: str,
    top_k: int = settings.rag_default_top_k,
    reranker: ProviderConfig | ProviderSnapshot | None = None,
) -> list[dict[str, Any]]:
    """Vector + BM25 search, fused with RRF, then ranked by the configured reranker."""
    scope = _scope_filter(ctx.scopes)
    if scope is None:
        return []
    # The reranker is required for retrieval. Fail at call time when it is empty.
    require_provider_configured(reranker, "reranker")

    vector = await ctx.embed(query)
    pool_size = max(
        top_k * settings.rag_pool,
        20,
        top_k,
        settings.rag_rerank_candidates,
    )
    base_cols = (
        Chunk.id,
        Chunk.document_id,
        Chunk.chunk_index,
        Chunk.text,
        Chunk.page,
        Chunk.boxes,
        Document.title,
    )

    async with ctx.session_factory() as db:
        vec_stmt = (
            select(*base_cols)
            .join(Document, Document.id == Chunk.document_id)
            .where(scope, Document.status == "ready")
            .order_by(Chunk.embedding.cosine_distance(vector))
            .limit(pool_size)
        )
        vec_rows = (await db.execute(vec_stmt)).all()

        # BM25 through pg_textsearch. `<@>` matches any term and returns the BM25
        # score as a negative number, so ascending puts the best first. The
        # score < 0 filter drops rows with no match and keeps the ordered index
        # scan; a `@@ tsquery` filter would force a seq scan and a sort.
        match_text = _bm25_query(query)
        fts_rows = []
        if match_text is not None:
            # The text config must match the one on the BM25 index.
            await db.execute(sql_text("SET LOCAL default_text_search_config = 'simple'"))
            score = Chunk.text.op("<@>")(func.to_bm25query(match_text, "ix_chunk_bm25"))
            fts_stmt = (
                select(*base_cols)
                .join(Document, Document.id == Chunk.document_id)
                .where(scope, Document.status == "ready", score < 0)
                .order_by(score.asc(), Chunk.id)
                .limit(pool_size)
            )
            fts_rows = (await db.execute(fts_stmt)).all()

    scores: dict[Any, float] = {}
    rows: dict[Any, Any] = {}
    for rank, row in enumerate(vec_rows):
        rows[row.id] = row
        scores[row.id] = scores.get(row.id, 0.0) + 1.0 / (settings.rag_rrf_k + rank)
    for rank, row in enumerate(fts_rows):
        rows[row.id] = rows.get(row.id, row)
        scores[row.id] = scores.get(row.id, 0.0) + 1.0 / (settings.rag_rrf_k + rank)

    # A question that names a company should favor that company's documents.
    boost = max(1.0, settings.rag_company_boost)
    for chunk_id, score in list(scores.items()):
        if _names_company(query, str(rows[chunk_id].title or "")):
            scores[chunk_id] = score * boost

    fused = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    if not fused:
        return []
    candidate_count = min(len(fused), max(top_k, settings.rag_rerank_candidates))
    candidates = fused[:candidate_count]
    documents = [_rerank_document(rows[chunk_id]) for chunk_id, _ in candidates]
    reranked = await rerank(reranker, query, documents)
    rescored = []
    for order, (index, relevance) in enumerate(reranked):
        chunk_id = candidates[index][0]
        score = relevance
        if _names_company(query, str(rows[chunk_id].title or "")):
            score *= boost
        rescored.append((chunk_id, score, order))
    rescored.sort(key=lambda item: (item[1], -item[2]), reverse=True)
    ranked = [(chunk_id, score) for chunk_id, score, _ in rescored[:top_k]]
    neighbor_map = await _same_page_neighbors(ctx, [rows[chunk_id] for chunk_id, _ in ranked])

    results = []
    seen: set[Any] = set()
    for chunk_id, score in ranked:
        row = rows[chunk_id]
        # Add the hit first, then the chunks next to it on the same page. This
        # keeps split tables and their totals together in the model's context.
        for item in [row, *neighbor_map.get(row.id, [])]:
            if item.id in seen:
                continue
            seen.add(item.id)
            results.append(
                {
                    "chunk_id": item.id,
                    "document_id": item.document_id,
                    "title": item.title,
                    "page": item.page,
                    "boxes": item.boxes or [],
                    "text": item.text,
                    "score": round(score, 5),
                }
            )
    return results


def build_rag_tool(
    ctx: ToolContext, reranker: ProviderConfig | ProviderSnapshot | None = None
) -> BaseTool:
    async def search(query: str, top_k: int = settings.rag_default_top_k) -> str:
        key = " ".join(query.lower().split())
        cached = ctx.search_cache.get(key)
        if cached is not None:
            return (
                "This exact query was already searched. Do not search again. "
                "Answer from the passages you have, or say that you cannot find it.\n\n" + cached
            )
        if ctx.search_count >= settings.rag_max_searches:
            return (
                "The search limit for this run is reached. Do not call "
                "search_knowledge_base again. Answer from the passages you have, "
                "or say that you cannot find the answer."
            )

        ctx.search_count += 1
        results = await retrieve(ctx, query, top_k, reranker)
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
            "passage you used, and cite no other passage. A passage may state a general "
            "rule; apply it to the question instead of saying the fact is missing. If no "
            "passage supports the answer, say that you cannot find it and cite nothing. "
            f"Search at most {settings.rag_max_searches} times per run; do not repeat the "
            "same query."
        ),
        args_schema=RagArgs,
    )
