"""One fixed provider row for each required kind

Revision ID: 0028_single_provider_rows
Revises: 0027_api_key_rotation
Create Date: 2026-12-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0028_single_provider_rows"
down_revision: str | Sequence[str] | None = "0027_api_key_rotation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE provider_config DROP CONSTRAINT IF EXISTS ck_provider_kind")
    op.add_column(
        "provider_config",
        sa.Column("vendor", sa.String(length=32), server_default="", nullable=False),
    )
    op.execute("UPDATE provider_config SET kind = 'web_search' WHERE kind = 'search'")

    # The old web search format and endpoint lived in extra. Move them to the
    # vendor and base_url columns that every provider row now shares.
    op.execute(
        """
        UPDATE provider_config
        SET vendor = CASE
                WHEN extra->>'format' IN ('tavily', 'brave', 'searxng', 'serper')
                    THEN extra->>'format'
                ELSE 'tavily'
            END,
            base_url = COALESCE(NULLIF(base_url, ''), extra->>'endpoint', ''),
            extra = CASE
                WHEN jsonb_typeof(extra) = 'object' THEN extra - 'format' - 'endpoint'
                ELSE '{}'::jsonb
            END
        WHERE kind = 'web_search'
        """
    )

    # Existing LLM and embedding rows keep their URLs, models and keys. Their
    # vendor is read from the URL when one matches a vendor preset.
    op.execute(
        """
        UPDATE provider_config
        SET vendor = CASE
                WHEN lower(base_url) LIKE '%mistral.ai%' THEN 'mistral'
                WHEN lower(base_url) LIKE '%anthropic.com%' THEN 'anthropic'
                WHEN lower(base_url) LIKE '%generativelanguage.googleapis.com%' THEN 'google'
                WHEN lower(base_url) LIKE '%groq.com%' THEN 'groq'
                WHEN lower(base_url) LIKE '%openrouter.ai%' THEN 'openrouter'
                WHEN base_url = '' OR lower(base_url) LIKE '%openai.com%' THEN 'openai'
                ELSE 'custom'
            END
        WHERE kind IN ('llm', 'embedding') AND vendor = ''
        """
    )

    # Keep the default/first row of each kind and drop the other rows.
    op.execute(
        """
        DELETE FROM provider_config p
        USING (
            SELECT id,
                   row_number() OVER (
                       PARTITION BY tenant_id, kind
                       ORDER BY is_default DESC, created_at ASC, id ASC
                   ) AS rank
            FROM provider_config
        ) ranked
        WHERE p.id = ranked.id AND ranked.rank > 1
        """
    )
    op.drop_column("provider_config", "is_default")
    op.drop_column("provider_config", "name")
    op.alter_column("provider_config", "vendor", server_default=None)
    op.create_index(
        "uq_provider_kind_tenant",
        "provider_config",
        ["tenant_id", "kind"],
        unique=True,
    )
    op.create_check_constraint(
        "ck_provider_kind",
        "provider_config",
        "kind in ('llm', 'embedding', 'web_search', 'reranker')",
    )

    # Every tenant gets all four fixed rows. Missing kinds start empty.
    op.execute(
        """
        INSERT INTO provider_config (id, tenant_id, kind, vendor, base_url, model, extra)
        SELECT gen_random_uuid(), t.id, k.kind, '', '', '', '{}'::jsonb
        FROM tenant t
        CROSS JOIN (
            VALUES ('llm'), ('embedding'), ('web_search'), ('reranker')
        ) AS k(kind)
        WHERE NOT EXISTS (
            SELECT 1 FROM provider_config p
            WHERE p.tenant_id = t.id AND p.kind = k.kind
        )
        """
    )


def downgrade() -> None:
    op.drop_constraint("ck_provider_kind", "provider_config", type_="check")
    op.drop_index("uq_provider_kind_tenant", table_name="provider_config")
    op.execute("DELETE FROM provider_config WHERE kind = 'reranker'")
    op.execute("UPDATE provider_config SET kind = 'search' WHERE kind = 'web_search'")
    op.add_column(
        "provider_config",
        sa.Column("is_default", sa.Boolean(), server_default=sa.text("true"), nullable=False),
    )
    op.add_column(
        "provider_config",
        sa.Column("name", sa.String(length=200), server_default="", nullable=False),
    )
    op.execute("UPDATE provider_config SET name = kind")
    op.alter_column("provider_config", "name", server_default=None)
    op.alter_column("provider_config", "is_default", server_default=None)
    op.drop_column("provider_config", "vendor")
    op.create_check_constraint(
        "ck_provider_kind",
        "provider_config",
        "kind in ('llm', 'embedding', 'search')",
    )
