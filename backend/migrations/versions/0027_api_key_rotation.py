"""API key rotation overlap

Revision ID: 0027_api_key_rotation
Revises: 0026_public_api
Create Date: 2026-12-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0027_api_key_rotation"
down_revision: str | Sequence[str] | None = "0026_public_api"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "api_key", sa.Column("previous_key_hash", sa.String(length=64), nullable=True)
    )
    op.add_column(
        "api_key", sa.Column("previous_key_prefix", sa.String(length=32), nullable=True)
    )
    op.add_column(
        "api_key",
        sa.Column("previous_key_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "uq_api_key_previous_key_hash",
        "api_key",
        ["previous_key_hash"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("uq_api_key_previous_key_hash", table_name="api_key")
    op.drop_column("api_key", "previous_key_expires_at")
    op.drop_column("api_key", "previous_key_prefix")
    op.drop_column("api_key", "previous_key_hash")
