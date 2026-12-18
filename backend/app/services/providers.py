from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ProviderConfig
from app.llm.gateway import LLMGateway
from app.llm.vendors import PROVIDER_KINDS


def new_provider_row(tenant_id: uuid.UUID, kind: str) -> ProviderConfig:
    return ProviderConfig(
        tenant_id=tenant_id,
        kind=kind,
        vendor="",
        base_url="",
        model="",
        extra={},
    )


async def ensure_provider_rows(
    db: AsyncSession, tenant_id: uuid.UUID
) -> list[ProviderConfig]:
    """Return the fixed provider rows of one tenant, creating missing ones."""
    rows = list((await db.scalars(select(ProviderConfig))).all())
    by_kind = {row.kind: row for row in rows}
    created = False
    for kind in PROVIDER_KINDS:
        if kind in by_kind:
            continue
        row = new_provider_row(tenant_id, kind)
        db.add(row)
        by_kind[kind] = row
        created = True
    if created:
        await db.commit()
    return [by_kind[kind] for kind in PROVIDER_KINDS if kind in by_kind]


def clear_provider_values(provider: ProviderConfig) -> None:
    provider.vendor = ""
    provider.base_url = ""
    provider.model = ""
    provider.api_key_encrypted = None
    provider.embedding_dim = None
    provider.input_price = None
    provider.output_price = None
    provider.extra = {}


async def test_provider(db: AsyncSession, provider: ProviderConfig) -> dict:
    """Run one connectivity test for a provider row through the gateway."""
    gateway = LLMGateway(db)
    try:
        if provider.kind == "embedding":
            vector = await gateway.embeddings_for(provider)
            return {"ok": True, "detail": f"Embedding size: {len(vector)}"}
        if provider.kind == "llm":
            model = await gateway.chat_model_for(provider)
            response = await model.ainvoke("Reply with the single word OK.")
            return {"ok": True, "detail": str(response.content)[:200]}
        if provider.kind == "web_search":
            results = await gateway.web_search(provider, "aref connectivity test", max_results=1)
            return {"ok": True, "detail": f"Search returned {len(results)} results."}
        if provider.kind == "reranker":
            ranking = await gateway.rerank(
                provider,
                "aref connectivity test",
                ["aref connectivity test document", "another document"],
            )
            return {"ok": True, "detail": f"Reranker returned {len(ranking)} scores."}
        return {"ok": False, "detail": "Unknown provider kind."}
    except Exception as exc:
        return {"ok": False, "detail": str(exc)[:500]}
