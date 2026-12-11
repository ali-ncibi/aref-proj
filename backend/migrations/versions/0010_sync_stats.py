"""connector sync counters for the admin page

Revision ID: 0010_sync_stats
Revises: 0009_connectors
Create Date: 2026-12-10
"""

import sqlalchemy as sa
from alembic import op

revision = "0010_sync_stats"
down_revision = "0009_connectors"
branch_labels = None
depends_on = None

COLUMNS = ("last_files_listed", "last_files_copied", "last_files_skipped")


def upgrade() -> None:
    for name in COLUMNS:
        op.add_column(
            "connector",
            sa.Column(name, sa.Integer(), nullable=False, server_default="0"),
        )


def downgrade() -> None:
    for name in COLUMNS:
        op.drop_column("connector", name)
