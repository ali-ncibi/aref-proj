"""admin conversation view log

Revision ID: 0008_conversation_view
Revises: 0007_agent_private_conversations
Create Date: 2026-12-10
"""

import sqlalchemy as sa
from alembic import op

revision = "0008_conversation_view"
down_revision = "0007_agent_private_conversations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "conversation_view",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("admin_id", sa.Uuid(), nullable=True),
        sa.Column("admin_email", sa.String(length=320), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=True),
        sa.Column("conversation_title", sa.String(length=300), nullable=False),
        sa.Column("agent_name", sa.String(length=200), nullable=False),
        sa.Column("owner_email", sa.String(length=320), nullable=False),
        sa.Column(
            "viewed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["admin_id"], ["user.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["conversation_id"], ["conversation.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_conversation_view_viewed_at", "conversation_view", ["viewed_at"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_conversation_view_viewed_at", table_name="conversation_view")
    op.drop_table("conversation_view")
