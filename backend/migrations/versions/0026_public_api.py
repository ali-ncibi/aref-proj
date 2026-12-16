"""public API keys and public conversations

Revision ID: 0026_public_api
Revises: 0025_message_feedback
Create Date: 2026-12-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0026_public_api"
down_revision: str | Sequence[str] | None = "0025_message_feedback"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCOPE = (
    "tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid "
    "OR current_setting('app.platform', true) = 'on'"
)


def upgrade() -> None:
    op.create_table(
        "api_key",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "tenant_id",
            sa.Uuid(),
            nullable=False,
            server_default=sa.text("NULLIF(current_setting('app.tenant_id', true), '')::uuid"),
        ),
        sa.Column("agent_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("key_prefix", sa.String(length=32), nullable=False),
        sa.Column("key_hash", sa.String(length=64), nullable=False),
        sa.Column("allowed_origins", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("rate_limit_per_minute", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("daily_message_limit", sa.Integer(), nullable=True),
        sa.Column("monthly_token_limit", sa.Integer(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("rate_limit_per_minute > 0", name="ck_api_key_rate_limit"),
        sa.CheckConstraint(
            "daily_message_limit is null or daily_message_limit >= 0",
            name="ck_api_key_daily_limit",
        ),
        sa.CheckConstraint(
            "monthly_token_limit is null or monthly_token_limit >= 0",
            name="ck_api_key_monthly_limit",
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["agent_id"], ["agent.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["user.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_api_key_tenant_id", "api_key", ["tenant_id"])
    op.create_index("ix_api_key_agent_id", "api_key", ["agent_id"])
    op.create_index("uq_api_key_key_hash", "api_key", ["key_hash"], unique=True)
    op.execute("ALTER TABLE api_key ENABLE ROW LEVEL SECURITY")
    # A key lookup happens before the tenant is known. It is limited to SELECT,
    # and every write still needs the tenant scope.
    op.execute(
        f"""
        CREATE POLICY tenant_isolation ON api_key
        USING ({SCOPE} OR current_setting('app.auth', true) = 'on')
        WITH CHECK ({SCOPE})
        """
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON api_key TO aref_app")

    op.execute("ALTER TABLE conversation ALTER COLUMN user_id DROP NOT NULL")
    op.add_column("conversation", sa.Column("api_key_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_conversation_api_key",
        "conversation",
        "api_key",
        ["api_key_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_conversation_api_key_id", "conversation", ["api_key_id"])

    op.add_column("run", sa.Column("api_key_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_run_api_key", "run", "api_key", ["api_key_id"], ["id"], ondelete="SET NULL"
    )
    op.create_index("ix_run_api_key_id", "run", ["api_key_id"])

    op.add_column("usage_event", sa.Column("api_key_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_usage_event_api_key",
        "usage_event",
        "api_key",
        ["api_key_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_usage_event_api_key_id", "usage_event", ["api_key_id"])


def downgrade() -> None:
    op.drop_index("ix_usage_event_api_key_id", table_name="usage_event")
    op.drop_constraint("fk_usage_event_api_key", "usage_event", type_="foreignkey")
    op.drop_column("usage_event", "api_key_id")

    op.drop_index("ix_run_api_key_id", table_name="run")
    op.drop_constraint("fk_run_api_key", "run", type_="foreignkey")
    op.drop_column("run", "api_key_id")

    # Public conversations have no user, so they cannot meet the old NOT NULL rule.
    op.execute("DELETE FROM conversation WHERE user_id IS NULL")
    op.drop_index("ix_conversation_api_key_id", table_name="conversation")
    op.drop_constraint("fk_conversation_api_key", "conversation", type_="foreignkey")
    op.drop_column("conversation", "api_key_id")
    op.execute("ALTER TABLE conversation ALTER COLUMN user_id SET NOT NULL")

    op.execute("DROP POLICY IF EXISTS tenant_isolation ON api_key")
    op.drop_index("uq_api_key_key_hash", table_name="api_key")
    op.drop_index("ix_api_key_agent_id", table_name="api_key")
    op.drop_index("ix_api_key_tenant_id", table_name="api_key")
    op.drop_table("api_key")
