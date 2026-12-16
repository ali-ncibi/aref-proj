"""BM25 keyword search through pg_search

Replaces the tsvector column and its GIN index with a ParadeDB BM25 index.
The vector column and its HNSW index stay as they are.

Revision ID: 0015_bm25
Revises: 0014_embedding_usage
Create Date: 2026-12-13
"""

import sqlalchemy as sa
from alembic import op

revision = "0015_bm25"
down_revision = "0014_embedding_usage"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_chunk_tsv_gin")
    op.execute("ALTER TABLE chunk DROP COLUMN IF EXISTS tsv")
    # A later revision replaced pg_search with pg_textsearch, so a new database
    # may not have pg_search at all. Then that revision builds the index.
    available = op.get_bind().execute(
        sa.text("select 1 from pg_available_extensions where name = 'pg_search'")
    ).first()
    if available is None:
        return
    # CASCADE also installs `vector`, which pg_search needs.
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_search CASCADE")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_chunk_bm25 ON chunk "
        "USING paradedb (id, text) WITH (key_field='id')"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_chunk_bm25")
    op.execute(
        "ALTER TABLE chunk ADD COLUMN IF NOT EXISTS tsv tsvector "
        "GENERATED ALWAYS AS (to_tsvector('simple', coalesce(text, ''))) STORED"
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_chunk_tsv_gin ON chunk USING gin (tsv)")
