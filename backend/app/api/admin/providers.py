from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException

from app.api.errors import to_http
from app.core.rbac import AdminUser, DbSession
from app.db.models import ProviderConfig
from app.llm.vendors import (
    KIND_LABELS,
    PROVIDER_KINDS,
    missing_labels,
    vendor_specs,
)
from app.schemas import ProviderKindOut, ProviderOut, ProviderUpdate, ProviderVendorOut
from app.services.providers import (
    ProviderError,
    clear_provider,
    ensure_provider_rows,
    get_provider,
)
from app.services.providers import test_provider as probe_provider
from app.services.providers import update_provider as save_provider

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


def _http_error(exc: ProviderError) -> HTTPException:
    return to_http(exc, {"not_found": 404})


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
    try:
        provider = await save_provider(
            db, provider_id, body.model_dump(exclude_unset=True)
        )
    except ProviderError as exc:
        raise _http_error(exc) from exc
    return _out(provider)


@router.post("/providers/{provider_id}/clear", response_model=ProviderOut)
async def clear_provider_route(
    provider_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> ProviderOut:
    try:
        provider = await clear_provider(db, provider_id)
    except ProviderError as exc:
        raise _http_error(exc) from exc
    return _out(provider)


@router.post("/providers/{provider_id}/test")
async def test_provider(
    provider_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> dict:
    try:
        provider = await get_provider(db, provider_id)
    except ProviderError as exc:
        raise _http_error(exc) from exc
    return await probe_provider(db, provider)
