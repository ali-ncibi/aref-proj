"""provider token prices

Revision ID: 0012_provider_prices
Revises: 0011_evaluations
Create Date: 2026-12-11
"""

import sqlalchemy as sa
from alembic import op

revision = "0012_provider_prices"
down_revision = "0011_evaluations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("provider_config", sa.Column("input_price", sa.Float(), nullable=True))
    op.add_column("provider_config", sa.Column("output_price", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("provider_config", "output_price")
    op.drop_column("provider_config", "input_price")
