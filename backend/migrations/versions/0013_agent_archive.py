"""agent archive status

Revision ID: 0013_agent_archive
Revises: 0012_provider_prices
Create Date: 2026-12-11
"""

from alembic import op

revision = "0013_agent_archive"
down_revision = "0012_provider_prices"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_agent_status", "agent", type_="check")
    op.create_check_constraint(
        "ck_agent_status", "agent", "status in ('draft', 'published', 'archived')"
    )


def downgrade() -> None:
    op.execute("update agent set status = 'draft' where status = 'archived'")
    op.drop_constraint("ck_agent_status", "agent", type_="check")
    op.create_check_constraint("ck_agent_status", "agent", "status in ('draft', 'published')")
