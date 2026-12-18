"""Add organization description to tenant

Revision ID: 0030_tenant_description
Revises: 0029_eval_question_company
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0030_tenant_description"
down_revision: str | Sequence[str] | None = "0029_eval_question_company"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "tenant",
        sa.Column("description", sa.Text(), server_default="", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("tenant", "description")
