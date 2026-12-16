"""reference answers, answer correctness and retrieval hits on evaluations

Revision ID: 0024_eval_scoring
Revises: 0023_tenant_default_null
Create Date: 2026-12-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0024_eval_scoring"
down_revision: str | Sequence[str] | None = "0023_tenant_default_null"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "eval_question",
        sa.Column("reference_answer", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column(
        "eval_result",
        sa.Column("reference_answer", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column("eval_result", sa.Column("correct", sa.Boolean(), nullable=True))
    op.add_column(
        "eval_result",
        sa.Column("score_method", sa.String(length=16), nullable=False, server_default=""),
    )
    op.add_column(
        "eval_result",
        sa.Column("score_reason", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column("eval_result", sa.Column("retrieval_hit", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("eval_result", "retrieval_hit")
    op.drop_column("eval_result", "score_reason")
    op.drop_column("eval_result", "score_method")
    op.drop_column("eval_result", "correct")
    op.drop_column("eval_result", "reference_answer")
    op.drop_column("eval_question", "reference_answer")
