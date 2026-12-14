"""BM25 keyword search through pg_search

Replaces the tsvector column and its GIN index with a ParadeDB BM25 index.
The vector column and its HNSW index stay as they are.

Revision ID: 0015_bm25
Revises: 0014_embedding_usage
Create Date: 2026-12-13
"""

from alembic import op

revision = "0015_bm25"
down_revision = "0014_embedding_usage"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # CASCADE also installs `vector`, which pg_search needs.
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_search CASCADE")
    op.execute("DROP INDEX IF EXISTS ix_chunk_tsv_gin")
    op.execute("ALTER TABLE chunk DROP COLUMN IF EXISTS tsv")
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
