from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.llm.gateway import LLMGateway
from app.adapters.llm.vendors import (
    KIND_LABELS,
    PROVIDER_KINDS,
    find_vendor,
    missing_labels,
    vendor_specs,
)
from app.core.errors import DomainError
from app.core.security import encrypt_secret
from app.data.models.providers import ProviderConfig
from app.schemas.providers import ProviderKindOut, ProviderOut, ProviderVendorOut


class ProviderError(DomainError):
    """A provider use case failed."""

    statuses = {"not_found": 404}


def new_provider_row(tenant_id: uuid.UUID, kind: str) -> ProviderConfig:
    return ProviderConfig(
        tenant_id=tenant_id,
        kind=kind,
        vendor="",
        base_url="",
        model="",
        extra={},
    )


async def ensure_provider_rows(db: AsyncSession, tenant_id: uuid.UUID) -> list[ProviderConfig]:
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


async def get_provider(db: AsyncSession, provider_id: uuid.UUID) -> ProviderConfig:
    provider = await db.get(ProviderConfig, provider_id)
    if provider is None:
        raise ProviderError("not_found", "Provider not found.")
    return provider


async def update_provider(
    db: AsyncSession, provider_id: uuid.UUID, changes: dict[str, Any]
) -> ProviderConfig:
    """Update one provider row and validate the complete result."""
    provider = await get_provider(db, provider_id)
    if changes.get("vendor") is not None:
        vendor = str(changes["vendor"]).strip()
        if find_vendor(provider.kind, vendor) is None:
            raise ProviderError(
                "invalid_vendor", "Choose a vendor from the list for this provider."
            )
        provider.vendor = vendor
    if changes.get("base_url") is not None:
        provider.base_url = str(changes["base_url"]).strip()
    if changes.get("model") is not None:
        provider.model = str(changes["model"]).strip()
    if changes.get("api_key") is not None:
        key = str(changes["api_key"]).strip()
        provider.api_key_encrypted = encrypt_secret(key) if key else None
    if "embedding_dim" in changes:
        provider.embedding_dim = changes["embedding_dim"]
    if "input_price" in changes:
        provider.input_price = changes["input_price"]
    if "output_price" in changes:
        provider.output_price = changes["output_price"]
    if changes.get("extra") is not None:
        provider.extra = changes["extra"] if provider.kind == "reranker" else {}

    problems = missing_labels(provider)
    if problems:
        await db.rollback()
        raise ProviderError(
            "provider_incomplete",
            "Fill all required fields: " + ", ".join(problems) + ".",
        )
    await db.commit()
    await db.refresh(provider)
    return provider


async def clear_provider(db: AsyncSession, provider_id: uuid.UUID) -> ProviderConfig:
    provider = await get_provider(db, provider_id)
    clear_provider_values(provider)
    await db.commit()
    await db.refresh(provider)
    return provider


def provider_out(provider: ProviderConfig) -> ProviderOut:
    missing = missing_labels(provider)
    return ProviderOut(
        id=provider.id,
        kind=provider.kind,
        vendor=provider.vendor or "",
        base_url=provider.base_url or "",
        model=provider.model or "",
        embedding_dim=provider.embedding_dim,
        input_price=provider.input_price,
        output_price=provider.output_price,
        has_api_key=bool(provider.api_key_encrypted),
        configured=not missing,
        missing=missing,
        extra=provider.extra or {},
    )


async def list_providers(db: AsyncSession, tenant_id: uuid.UUID) -> list[ProviderOut]:
    rows = await ensure_provider_rows(db, tenant_id)
    return [provider_out(row) for row in rows]


def provider_vendor_kinds() -> list[ProviderKindOut]:
    return [
        ProviderKindOut(
            kind=kind,
            label=KIND_LABELS[kind],
            vendors=[
                ProviderVendorOut(
                    id=spec.id,
                    label=spec.label,
                    base_url=spec.base_url,
                    default_model=spec.default_model,
                )
                for spec in vendor_specs(kind)
            ],
        )
        for kind in PROVIDER_KINDS
    ]


async def save_provider(
    db: AsyncSession, provider_id: uuid.UUID, changes: dict[str, Any]
) -> ProviderOut:
    return provider_out(await update_provider(db, provider_id, changes))


async def clear_provider_out(db: AsyncSession, provider_id: uuid.UUID) -> ProviderOut:
    return provider_out(await clear_provider(db, provider_id))


async def test_provider_by_id(db: AsyncSession, provider_id: uuid.UUID) -> dict:
    provider = await get_provider(db, provider_id)
    return await test_provider(db, provider)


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
