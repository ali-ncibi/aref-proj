from __future__ import annotations

import uuid
from typing import Any

from pydantic import BaseModel, Field

from app.schemas.base import ORMModel


class ProviderOut(ORMModel):
    id: uuid.UUID
    kind: str
    vendor: str
    base_url: str
    model: str
    embedding_dim: int | None = None
    input_price: float | None = None
    output_price: float | None = None
    has_api_key: bool = False
    configured: bool = False
    missing: list[str] = Field(default_factory=list)
    extra: dict[str, Any] = Field(default_factory=dict)


class ProviderUpdate(BaseModel):
    vendor: str | None = None
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None
    embedding_dim: int | None = Field(default=None, ge=1)
    input_price: float | None = Field(default=None, ge=0)
    output_price: float | None = Field(default=None, ge=0)
    extra: dict[str, Any] | None = None


class ProviderVendorOut(BaseModel):
    id: str
    label: str
    base_url: str = ""
    default_model: str = ""


class ProviderKindOut(BaseModel):
    kind: str
    label: str
    vendors: list[ProviderVendorOut] = Field(default_factory=list)
