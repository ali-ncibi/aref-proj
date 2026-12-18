from __future__ import annotations

import uuid

from fastapi import APIRouter

from app.api.deps import AdminUser, DbSession
from app.schemas import ProviderKindOut, ProviderOut, ProviderUpdate
from app.services import providers as provider_service

router = APIRouter()


@router.get("/providers", response_model=list[ProviderOut])


async def list_providers(admin: AdminUser, db: DbSession) -> list[ProviderOut]:
    assert admin.tenant_id is not None
    return await provider_service.list_providers(db, admin.tenant_id)


@router.get("/providers/vendors", response_model=list[ProviderKindOut])


async def list_provider_vendors(admin: AdminUser) -> list[ProviderKindOut]:
    return provider_service.provider_vendor_kinds()


@router.patch("/providers/{provider_id}", response_model=ProviderOut)


async def update_provider(
    provider_id: uuid.UUID, body: ProviderUpdate, admin: AdminUser, db: DbSession
) -> ProviderOut:
    return await provider_service.save_provider(
        db, provider_id, body.model_dump(exclude_unset=True)
    )


@router.post("/providers/{provider_id}/clear", response_model=ProviderOut)


async def clear_provider_route(
    provider_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> ProviderOut:
    return await provider_service.clear_provider_out(db, provider_id)


@router.post("/providers/{provider_id}/test")


async def test_provider(
    provider_id: uuid.UUID, admin: AdminUser, db: DbSession
) -> dict:
    return await provider_service.test_provider_by_id(db, provider_id)
