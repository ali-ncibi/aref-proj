"""Remove tool filtering from grants.

The agent's Tools tab is the only source of truth for the tools of an agent.

Revision ID: 0005_drop_grant_allowed_tools
Revises: 0004_unique_grants
Create Date: 2026-12-09
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0005_drop_grant_allowed_tools"
down_revision = "0004_unique_grants"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("grant", "allowed_tools")


def downgrade() -> None:
    op.add_column("grant", sa.Column("allowed_tools", JSONB(), nullable=True))
