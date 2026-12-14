"""BM25 through pg_textsearch instead of pg_search

pg_search is AGPL-3.0. pg_textsearch does the same BM25 work under the
PostgreSQL License, so the product can ship without AGPL obligations.

Revision ID: 0017_pg_textsearch
Revises: 0016_eval_expected_doc
Create Date: 2026-12-13
"""

from alembic import op

revision = "0017_pg_textsearch"
down_revision = "0016_eval_expected_doc"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_chunk_bm25")
    op.execute("DROP EXTENSION IF EXISTS pg_search")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_textsearch")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_chunk_bm25 ON chunk "
        "USING bm25 (text) WITH (text_config='simple')"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_chunk_bm25")
    op.execute("DROP EXTENSION IF EXISTS pg_textsearch")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_search CASCADE")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_chunk_bm25 ON chunk "
        "USING paradedb (id, text) WITH (key_field='id')"
    )
