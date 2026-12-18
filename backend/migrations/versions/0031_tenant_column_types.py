"""Match tenant column types and unique constraints to the models

Revision ID: 0031_tenant_column_types
Revises: 0030_tenant_description
Create Date: 2026-12-18
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0031_tenant_column_types"
down_revision: str | Sequence[str] | None = "0030_tenant_description"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_COLUMNS = (
    ("slug", 64),
    ("name", 200),
    ("status", 16),
    ("oidc_issuer", 500),
    ("oidc_client_id", 500),
    ("oidc_redirect_url", 1000),
    ("oidc_admin_group", 200),
    ("oidc_scope", 300),
)


def upgrade() -> None:
    for name, length in _TENANT_COLUMNS:
        op.alter_column(
            "tenant",
            name,
            type_=sa.String(length=length),
            existing_type=sa.Text(),
            existing_nullable=False,
        )
    op.alter_column(
        "tenant_domain",
        "domain",
        type_=sa.String(length=255),
        existing_type=sa.Text(),
        existing_nullable=False,
    )
    op.drop_index("uq_tenant_slug", table_name="tenant")
    op.create_unique_constraint("tenant_slug_key", "tenant", ["slug"])
    op.drop_index("uq_tenant_domain_domain", table_name="tenant_domain")
    op.create_unique_constraint("tenant_domain_domain_key", "tenant_domain", ["domain"])


def downgrade() -> None:
    op.drop_constraint("tenant_domain_domain_key", "tenant_domain", type_="unique")
    op.create_index("uq_tenant_domain_domain", "tenant_domain", ["domain"], unique=True)
    op.drop_constraint("tenant_slug_key", "tenant", type_="unique")
    op.create_index("uq_tenant_slug", "tenant", ["slug"], unique=True)
    op.alter_column(
        "tenant_domain",
        "domain",
        type_=sa.Text(),
        existing_type=sa.String(length=255),
        existing_nullable=False,
    )
    for name, length in _TENANT_COLUMNS:
        op.alter_column(
            "tenant",
            name,
            type_=sa.Text(),
            existing_type=sa.String(length=length),
            existing_nullable=False,
        )
