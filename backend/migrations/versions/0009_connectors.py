"""drive connectors with admin OAuth app and admin action log

Revision ID: 0009_connectors
Revises: 0008_conversation_view
Create Date: 2026-12-10
"""

import sqlalchemy as sa
from alembic import op

revision = "0009_connectors"
down_revision = "0008_conversation_view"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "connector_app",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("client_id", sa.String(length=500), nullable=False),
        sa.Column("client_secret_encrypted", sa.Text(), nullable=True),
        sa.Column("scopes", sa.String(length=500), nullable=False),
        sa.Column("redirect_url", sa.String(length=1000), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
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
        sa.CheckConstraint("kind in ('drive')", name="ck_connector_app_kind"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("kind"),
    )

    op.add_column(
        "connector",
        sa.Column("folder_id", sa.String(length=200), nullable=False, server_default=""),
    )
    op.add_column(
        "connector",
        sa.Column("account_email", sa.String(length=320), nullable=False, server_default=""),
    )
    op.add_column("connector", sa.Column("refresh_token_encrypted", sa.Text(), nullable=True))
    op.drop_constraint("ck_connector_kind", "connector", type_="check")
    op.create_check_constraint("ck_connector_kind", "connector", "kind in ('drive')")

    op.add_column(
        "document",
        sa.Column("remote_version", sa.String(length=200), nullable=False, server_default=""),
    )
    op.add_column("document", sa.Column("connector_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_document_connector_id",
        "document",
        "connector",
        ["connector_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.create_table(
        "audit_event",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("actor_email", sa.String(length=320), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("target", sa.String(length=300), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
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
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_audit_event_created_at", "audit_event", ["created_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_audit_event_created_at", table_name="audit_event")
    op.drop_table("audit_event")

    op.drop_constraint("fk_document_connector_id", "document", type_="foreignkey")
    op.drop_column("document", "connector_id")
    op.drop_column("document", "remote_version")

    op.drop_constraint("ck_connector_kind", "connector", type_="check")
    op.create_check_constraint(
        "ck_connector_kind", "connector", "kind in ('sharepoint', 'drive')"
    )
    op.drop_column("connector", "refresh_token_encrypted")
    op.drop_column("connector", "account_email")
    op.drop_column("connector", "folder_id")

    op.drop_table("connector_app")
