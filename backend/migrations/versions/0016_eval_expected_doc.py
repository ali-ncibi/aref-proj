"""expected document on evaluation questions

Adds the document that a question must retrieve, so retrieval can be scored
with recall and hit rate.

Revision ID: 0016_eval_expected_doc
Revises: 0015_bm25
Create Date: 2026-12-13
"""

import sqlalchemy as sa
from alembic import op

revision = "0016_eval_expected_doc"
down_revision = "0015_bm25"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("eval_question", sa.Column("expected_document_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_eval_question_expected_document",
        "eval_question",
        "document",
        ["expected_document_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_eval_question_expected_document", "eval_question", type_="foreignkey"
    )
    op.drop_column("eval_question", "expected_document_id")
