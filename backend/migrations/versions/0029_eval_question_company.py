"""Add company context to evaluation questions

Revision ID: 0029_eval_question_company
Revises: 0028_single_provider_rows
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0029_eval_question_company"
down_revision: str | Sequence[str] | None = "0028_single_provider_rows"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "eval_question",
        sa.Column("company", sa.Text(), server_default="", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("eval_question", "company")
