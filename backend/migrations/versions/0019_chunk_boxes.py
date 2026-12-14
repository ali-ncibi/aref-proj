"""Store the position of each chunk on its PDF page

The preview highlighted a passage by searching the page again, which was slow
and guessed on dense pages. The boxes are found once, at ingestion, and saved.

Revision ID: 0019_chunk_boxes
Revises: 0018_eval_expect_absent
Create Date: 2026-12-14
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0019_chunk_boxes"
down_revision = "0018_eval_expect_absent"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("chunk", sa.Column("boxes", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("chunk", "boxes")
