"""Payloads of the platform console: tenants, their limits and their SSO."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field


class TenantLimits(BaseModel):
    """A null value means the tenant has no limit for that item."""

    users: int | None = None
    storage_bytes: int | None = None
    monthly_tokens: int | None = None
    daily_messages: int | None = None
    agents: int | None = None
    knowledge_bases: int | None = None


class TenantLimitsUpdate(BaseModel):
    users: int | None = None
    storage_bytes: int | None = None
    monthly_tokens: int | None = None
    daily_messages: int | None = None
    agents: int | None = None
    knowledge_bases: int | None = None


class TenantCounts(BaseModel):
    users: int = 0
    agents: int = 0
    knowledge_bases: int = 0
    documents: int = 0
    storage_bytes: int = 0


class TenantOidc(BaseModel):
    issuer: str = ""
    client_id: str = ""
    redirect_url: str = ""
    admin_group: str = ""
    scope: str = "openid email profile"


class TenantOidcUpdate(BaseModel):
    issuer: str | None = None
    client_id: str | None = None
    redirect_url: str | None = None
    admin_group: str | None = None
    scope: str | None = None


class TenantOut(BaseModel):
    id: uuid.UUID
    slug: str
    name: str
    description: str
    status: str
    domains: list[str] = Field(default_factory=list)
    limits: TenantLimits = Field(default_factory=TenantLimits)
    counts: TenantCounts = Field(default_factory=TenantCounts)
    oidc: TenantOidc = Field(default_factory=TenantOidc)
    # The secret itself never leaves the server.
    has_oidc_secret: bool = False
    created_at: datetime


class TenantCreate(BaseModel):
    name: str
    slug: str
    description: str = Field(default="", max_length=4000)
    domains: list[str] = Field(default_factory=list)
    # Optional first admin, created in the same transaction as the tenant.
    admin_email: EmailStr | None = None
    admin_password: str | None = None
    admin_name: str = ""
    oidc: TenantOidcUpdate | None = None
    oidc_client_secret: str | None = None


class TenantUpdate(BaseModel):
    """Send every limit you want to keep; a null limit means no limit."""

    name: str | None = None
    description: str | None = Field(default=None, max_length=4000)
    status: str | None = None
    domains: list[str] | None = None
    limits: TenantLimitsUpdate | None = None
    oidc: TenantOidcUpdate | None = None
    # An empty string clears the stored secret.
    oidc_client_secret: str | None = None


class TenantAdminCreate(BaseModel):
    """The first admin of a tenant, so its people can sign in."""

    # Same rule as sign-in, so a created admin can always sign in.
    email: EmailStr
    password: str
    name: str = ""


class PurgeRequest(BaseModel):
    confirm: bool = False
