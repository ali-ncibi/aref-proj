"""agent private conversations

Revision ID: 0007_agent_private_conversations
Revises: 0006_mcp_servers
Create Date: 2026-12-10
"""

import sqlalchemy as sa
from alembic import op

revision = "0007_agent_private_conversations"
down_revision = "0006_mcp_servers"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agent",
        sa.Column(
            "private_conversations",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    op.drop_column("agent", "private_conversations")
