"""Drop the license table

The instance license feature is gone, so its table is no longer needed. The
table may be absent on a new database, where the initial schema never made it.

Revision ID: 0020_drop_license
Revises: 0019_chunk_boxes
Create Date: 2026-12-14
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0020_drop_license"
down_revision: str | None = "0019_chunk_boxes"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.execute("DROP TABLE IF EXISTS license")


def downgrade() -> None:
    op.create_table(
        "license",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("company", sa.String(length=300), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("seats", sa.Integer(), nullable=True),
        sa.Column("features", sa.dialects.postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("verified", sa.Boolean(), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("raw", sa.Text(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
