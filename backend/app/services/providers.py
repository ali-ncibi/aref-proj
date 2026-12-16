from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ProviderConfig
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
