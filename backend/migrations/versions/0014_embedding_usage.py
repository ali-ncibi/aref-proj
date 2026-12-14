"""embedding usage tokens

Revision ID: 0014_embedding_usage
Revises: 0013_agent_archive
Create Date: 2026-12-11
"""

import sqlalchemy as sa
from alembic import op

revision = "0014_embedding_usage"
down_revision = "0013_agent_archive"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "run",
        sa.Column("embedding_tokens", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "usage_event",
        sa.Column("embedding_tokens", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("usage_event", "embedding_tokens")
    op.drop_column("run", "embedding_tokens")
