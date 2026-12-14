"""An evaluation question can expect that the documents do not hold the fact

A correct answer to such a question says that the fact is missing and cites
nothing. When the agent cites a passage, it over-answered.

Revision ID: 0018_eval_expect_absent
Revises: 0017_pg_textsearch
Create Date: 2026-12-13
"""

import sqlalchemy as sa
from alembic import op

revision = "0018_eval_expect_absent"
down_revision = "0017_pg_textsearch"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "eval_question",
        sa.Column("expect_absent", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("eval_question", "expect_absent")
