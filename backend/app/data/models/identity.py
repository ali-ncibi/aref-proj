from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from app.core.config import settings
from app.data.base import Base, Timestamped, _uuid


class Tenant(Timestamped, Base):
    """One company. Every other row belongs to exactly one tenant."""

    __tablename__ = "tenant"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    slug: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    limit_users: Mapped[int | None] = mapped_column(Integer)
    limit_storage_bytes: Mapped[int | None] = mapped_column(BigInteger)
    limit_monthly_tokens: Mapped[int | None] = mapped_column(BigInteger)
    limit_daily_messages: Mapped[int | None] = mapped_column(Integer)
    limit_agents: Mapped[int | None] = mapped_column(Integer)
    limit_knowledge_bases: Mapped[int | None] = mapped_column(Integer)
    oidc_issuer: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    oidc_client_id: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    oidc_client_secret_encrypted: Mapped[str | None] = mapped_column(Text)
    oidc_redirect_url: Mapped[str] = mapped_column(String(1000), nullable=False, default="")
    oidc_admin_group: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    oidc_scope: Mapped[str] = mapped_column(
        String(300), nullable=False, default="openid email profile"
    )

    __table_args__ = (
        CheckConstraint("status in ('active', 'disabled')", name="ck_tenant_status"),
        UniqueConstraint("slug", name="tenant_slug_key"),
    )


class TenantDomain(Timestamped, Base):
    """An email domain that sends its people to one tenant."""

    __tablename__ = "tenant_domain"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    domain: Mapped[str] = mapped_column(String(255), nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            ondelete="CASCADE",
            name="fk_tenant_domain_tenant",
        ),
        UniqueConstraint("domain", name="tenant_domain_domain_key"),
        Index("ix_tenant_domain_tenant_id", "tenant_id"),
    )


class User(Timestamped, Base):
    __tablename__ = "user"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("tenant.id", ondelete="CASCADE"), index=True
    )
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    password_hash: Mapped[str | None] = mapped_column(String(255))
    external_id: Mapped[str | None] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="member")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_platform_admin: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    __table_args__ = (
        CheckConstraint("role in ('admin', 'member')", name="ck_user_role"),
        Index("uq_user_email_tenant", "tenant_id", "email", unique=True),
        Index("uq_user_external_tenant", "tenant_id", "external_id", unique=True),
    )


class Group(Timestamped, Base):
    __tablename__ = "group"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("tenant.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        server_default=text("NULLIF(current_setting('app.tenant_id', true), '')::uuid"),
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")

    __table_args__ = (Index("uq_group_name_tenant", "tenant_id", "name", unique=True),)


class GroupMember(Base):
    __tablename__ = "group_member"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("tenant.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        server_default=text("NULLIF(current_setting('app.tenant_id', true), '')::uuid"),
    )
    group_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("group.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
    )


class ApiKey(Timestamped, Base):
    """A scoped public key for one published agent."""

    __tablename__ = "api_key"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("tenant.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        server_default=text("NULLIF(current_setting('app.tenant_id', true), '')::uuid"),
    )
    agent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agent.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    key_prefix: Mapped[str] = mapped_column(String(32), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    previous_key_hash: Mapped[str | None] = mapped_column(String(64))
    previous_key_prefix: Mapped[str | None] = mapped_column(String(32))
    previous_key_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    allowed_origins: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    rate_limit_per_minute: Mapped[int] = mapped_column(
        Integer, nullable=False, default=settings.public_rate_limit_per_minute
    )
    daily_message_limit: Mapped[int | None] = mapped_column(Integer)
    monthly_token_limit: Mapped[int | None] = mapped_column(Integer)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("user.id", ondelete="SET NULL")
    )
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("rate_limit_per_minute > 0", name="ck_api_key_rate_limit"),
        CheckConstraint(
            "daily_message_limit is null or daily_message_limit >= 0",
            name="ck_api_key_daily_limit",
        ),
        CheckConstraint(
            "monthly_token_limit is null or monthly_token_limit >= 0",
            name="ck_api_key_monthly_limit",
        ),
        Index("uq_api_key_key_hash", "key_hash", unique=True),
        Index("uq_api_key_previous_key_hash", "previous_key_hash", unique=True),
    )
