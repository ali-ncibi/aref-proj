"""Agent deletion: remove its runs, keep usage totals.

Revision ID: 0002_agent_delete_rules
Revises: 9aadf420a98f
Create Date: 2026-12-09
"""

from alembic import op

revision = "0002_agent_delete_rules"
down_revision = "9aadf420a98f"
branch_labels = None
depends_on = None


def _replace(name: str, table: str, column: str, remote: str, ondelete: str | None) -> None:
    op.drop_constraint(name, table, type_="foreignkey")
    op.create_foreign_key(
        name, table, remote, [column], ["id"], ondelete=ondelete
    )


def upgrade() -> None:
    # A deleted agent takes its run history with it.
    _replace("run_agent_id_fkey", "run", "agent_id", "agent", "CASCADE")
    _replace(
        "run_agent_version_id_fkey", "run", "agent_version_id", "agent_version", "CASCADE"
    )
    # Usage totals stay, without an agent to attribute them to.
    _replace("usage_event_agent_id_fkey", "usage_event", "agent_id", "agent", "SET NULL")


def downgrade() -> None:
    _replace("run_agent_id_fkey", "run", "agent_id", "agent", None)
    _replace(
        "run_agent_version_id_fkey", "run", "agent_version_id", "agent_version", None
    )
    _replace("usage_event_agent_id_fkey", "usage_event", "agent_id", "agent", None)
