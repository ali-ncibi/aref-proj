"""reader feedback on assistant answers

Revision ID: 0025_message_feedback
Revises: 0024_eval_scoring
Create Date: 2026-12-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0025_message_feedback"
down_revision: str | Sequence[str] | None = "0024_eval_scoring"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "message",
        sa.Column("feedback", sa.String(length=8), nullable=False, server_default=""),
    )
    op.add_column(
        "message",
        sa.Column("feedback_note", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column("message", sa.Column("feedback_by", sa.Uuid(), nullable=True))
    op.add_column(
        "message", sa.Column("feedback_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_foreign_key(
        "fk_message_feedback_by_user",
        "message",
        "user",
        ["feedback_by"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_check_constraint(
        "ck_message_feedback", "message", "feedback in ('', 'up', 'down')"
    )


def downgrade() -> None:
    op.drop_constraint("ck_message_feedback", "message", type_="check")
    op.drop_constraint("fk_message_feedback_by_user", "message", type_="foreignkey")
    op.drop_column("message", "feedback_at")
    op.drop_column("message", "feedback_by")
    op.drop_column("message", "feedback_note")
    op.drop_column("message", "feedback")
