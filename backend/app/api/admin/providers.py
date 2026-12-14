from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select, update

from app.agents.tools.web_search import run_web_search
from app.core.rbac import AdminUser, DbSession
from app.core.security import encrypt_secret
from app.db.models import ProviderConfig
from app.llm.gateway import LLMGateway
from app.schemas import ProviderCreate, ProviderOut, ProviderUpdate

router = APIRouter()


def _out(provider: ProviderConfig) -> ProviderOut:
    return ProviderOut(
        id=provider.id,
        kind=provider.kind,
        name=provider.name,
        base_url=provider.base_url,
        model=provider.model,
        embedding_dim=provider.embedding_dim,
        input_price=provider.input_price,
        output_price=provider.output_price,
        is_default=provider.is_default,
        has_api_key=bool(provider.api_key_encrypted),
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


@router.get("/providers", response_model=list[ProviderOut])
async def list_providers(admin: AdminUser, db: DbSession) -> list[ProviderOut]:
    rows = (await db.scalars(select(ProviderConfig).order_by(ProviderConfig.kind))).all()
    return [_out(row) for row in rows]


@router.post("/providers", response_model=ProviderOut, status_code=201)
async def create_provider(body: ProviderCreate, admin: AdminUser, db: DbSession) -> ProviderOut:
    if body.is_default:
        await db.execute(
            update(ProviderConfig).where(ProviderConfig.kind == body.kind).values(is_default=False)
        )
    provider = ProviderConfig(
        kind=body.kind,
        name=body.name,
        base_url=body.base_url,
        model=body.model,
        api_key_encrypted=encrypt_secret(body.api_key) if body.api_key else None,
        embedding_dim=body.embedding_dim,
        input_price=body.input_price,
        output_price=body.output_price,
        is_default=body.is_default,
        extra=body.extra,
    )
    db.add(provider)
    await db.commit()
    await db.refresh(provider)
    return _out(provider)


@router.patch("/providers/{provider_id}", response_model=ProviderOut)
async def update_provider(
    provider_id: uuid.UUID, body: ProviderUpdate, admin: AdminUser, db: DbSession
) -> ProviderOut:
    provider = await _provider_or_404(db, provider_id)
    if body.name is not None:
        provider.name = body.name
    if body.base_url is not None:
        provider.base_url = body.base_url
    if body.model is not None:
        provider.model = body.model
    if body.api_key is not None:
        provider.api_key_encrypted = encrypt_secret(body.api_key) if body.api_key else None
    if body.embedding_dim is not None:
        provider.embedding_dim = body.embedding_dim
    # An explicit null clears the price, so check which fields the request sent.
    if "input_price" in body.model_fields_set:
        provider.input_price = body.input_price
    if "output_price" in body.model_fields_set:
        provider.output_price = body.output_price
    if body.extra is not None:
        provider.extra = body.extra
    if body.is_default is not None:
        if body.is_default:
            await db.execute(
                update(ProviderConfig)
                .where(ProviderConfig.kind == provider.kind, ProviderConfig.id != provider.id)
                .values(is_default=False)
            )
        provider.is_default = body.is_default
    await db.commit()
    await db.refresh(provider)
    return _out(provider)


@router.delete("/providers/{provider_id}", status_code=204)
async def delete_provider(provider_id: uuid.UUID, admin: AdminUser, db: DbSession) -> None:
    provider = await _provider_or_404(db, provider_id)
    await db.delete(provider)
    await db.commit()


@router.post("/providers/{provider_id}/test")
async def test_provider(provider_id: uuid.UUID, admin: AdminUser, db: DbSession) -> dict:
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
        if provider.kind == "search":
            results = await run_web_search(provider, "aref connectivity test", max_results=1)
            return {"ok": True, "detail": f"Search returned {len(results)} results."}
        return {"ok": True, "detail": "Nothing to test for this provider."}
    except Exception as exc:
        return {"ok": False, "detail": str(exc)[:500]}
