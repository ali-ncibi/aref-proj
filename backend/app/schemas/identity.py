from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field

from app.schemas.base import ORMModel


class UserOut(ORMModel):
    id: uuid.UUID
    email: str
    name: str
    role: str
    is_active: bool
    external_id: str | None = None
    created_at: datetime


class UserCreate(BaseModel):
    email: EmailStr
    name: str = ""
    password: str | None = Field(default=None, min_length=8)
    role: Literal["admin", "member"] = "member"


class UserUpdate(BaseModel):
    name: str | None = None
    role: Literal["admin", "member"] | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=8)


class GroupOut(ORMModel):
    id: uuid.UUID
    name: str
    description: str


class GroupCreate(BaseModel):
    name: str
    description: str = ""


class GroupMembers(BaseModel):
    user_ids: list[uuid.UUID]


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class GrantOut(ORMModel):
    id: uuid.UUID
    subject_type: str
    user_id: uuid.UUID | None = None
    group_id: uuid.UUID | None = None
    agent_id: uuid.UUID
    daily_message_limit: int | None = None
    monthly_token_limit: int | None = None
    expires_at: datetime | None = None


class GrantCreate(BaseModel):
    subject_type: Literal["user", "group"]
    user_id: uuid.UUID | None = None
    group_id: uuid.UUID | None = None
    agent_id: uuid.UUID
    daily_message_limit: int | None = Field(default=None, ge=0)
    monthly_token_limit: int | None = Field(default=None, ge=0)
    expires_at: datetime | None = None


class GrantUpdate(BaseModel):
    daily_message_limit: int | None = Field(default=None, ge=0)
    monthly_token_limit: int | None = Field(default=None, ge=0)
    expires_at: datetime | None = None


class GrantSummary(BaseModel):
    agent_id: uuid.UUID
    daily_message_limit: int | None = None
    monthly_token_limit: int | None = None
    expires_at: datetime | None = None


class TenantSummary(BaseModel):
    id: uuid.UUID
    slug: str
    name: str


class OrganizationOut(BaseModel):
    name: str
    description: str
    agent_context: str


class OrganizationUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=4000)


class MeOut(BaseModel):
    user: UserOut
    grants: list[GrantSummary]
    tenant: TenantSummary | None = None
    is_platform_admin: bool = False
