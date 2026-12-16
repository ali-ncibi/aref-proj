from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, status

from app.agents.tools.web_search import run_web_search
from app.core.rbac import AdminUser, DbSession
from app.core.security import encrypt_secret
from app.db.models import ProviderConfig
from app.llm.gateway import LLMGateway
from app.llm.rerank import rerank
from app.llm.vendors import (
    KIND_LABELS,
    PROVIDER_KINDS,
    find_vendor,
    missing_labels,
    vendor_specs,
)
from app.schemas import ProviderKindOut, ProviderOut, ProviderUpdate, ProviderVendorOut
from app.services.providers import clear_provider_values, ensure_provider_rows

router = APIRouter()


def _out(provider: ProviderConfig) -> ProviderOut:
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


async def _provider_or_404(db, provider_id: uuid.UUID) -> ProviderConfig:
    provider = await db.get(ProviderConfig, provider_id)
    if provider is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Provider not found."},
        )
    return provider


def _bad(code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail={"code": code, "message": message},
    )


@router.get("/providers", response_model=list[ProviderOut])
async def list_providers(admin: AdminUser, db: DbSession) -> list[ProviderOut]:
    assert admin.tenant_id is not None
    rows = await ensure_provider_rows(db, admin.tenant_id)
    return [_out(row) for row in rows]


@router.get("/providers/vendors", response_model=list[ProviderKindOut])
async def list_provider_vendors(admin: AdminUser) -> list[ProviderKindOut]:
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


@router.patch("/providers/{provider_id}", response_model=ProviderOut)
async def update_provider(
    provider_id: uuid.UUID, body: ProviderUpdate, admin: AdminUser, db: DbSession
) -> ProviderOut:
    provider = await _provider_or_404(db, provider_id)
    if body.vendor is not None:
        vendor = body.vendor.strip()
        if find_vendor(provider.kind, vendor) is None:
            raise _bad("invalid_vendor", "Choose a vendor from the list for this provider.")
        provider.vendor = vendor
    if body.base_url is not None:
        provider.base_url = body.base_url.strip()
    if body.model is not None:
        provider.model = body.model.strip()
    if body.api_key is not None:
        key = body.api_key.strip()
        provider.api_key_encrypted = encrypt_secret(key) if key else None
    if "embedding_dim" in body.model_fields_set:
        provider.embedding_dim = body.embedding_dim
    # An explicit null clears the price, so check which fields the request sent.
    if "input_price" in body.model_fields_set:
        provider.input_price = body.input_price
    if "output_price" in body.model_fields_set:
        provider.output_price = body.output_price
    if body.extra is not None:
        provider.extra = body.extra if provider.kind == "reranker" else {}

    problems = missing_labels(provider)
    if problems:
        await db.rollback()
        raise _bad(
            "provider_incomplete",
            "Fill all required fields: " + ", ".join(problems) + ".",
        )
    await db.commit()
    await db.refresh(provider)
    return _out(provider)


@router.post("/providers/{provider_id}/clear", response_model=ProviderOut)
async def clear_provider(
    provider_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> ProviderOut:
    provider = await _provider_or_404(db, provider_id)
    clear_provider_values(provider)
    await db.commit()
    await db.refresh(provider)
    return _out(provider)


@router.post("/providers/{provider_id}/test")
async def test_provider(
    provider_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> dict:
    provider = await _provider_or_404(db, provider_id)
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
            results = await run_web_search(provider, "aref connectivity test", max_results=1)
            return {"ok": True, "detail": f"Search returned {len(results)} results."}
        if provider.kind == "reranker":
            ranking = await rerank(
                provider,
                "aref connectivity test",
                ["aref connectivity test document", "another document"],
            )
            return {"ok": True, "detail": f"Reranker returned {len(ranking)} scores."}
        return {"ok": False, "detail": "Unknown provider kind."}
    except Exception as exc:
        return {"ok": False, "detail": str(exc)[:500]}
