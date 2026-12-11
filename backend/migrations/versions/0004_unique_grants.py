"""Merge duplicate grants and allow one grant per subject and agent.

Revision ID: 0004_unique_grants
Revises: 0003_kb_search_tool
Create Date: 2026-12-09
"""

import json
from collections import defaultdict

import sqlalchemy as sa
from alembic import op

revision = "0004_unique_grants"
down_revision = "0003_kb_search_tool"
branch_labels = None
depends_on = None


def _merge_duplicates() -> None:
    conn = op.get_bind()
    rows = (
        conn.execute(
            sa.text(
                'select id, subject_type, user_id, group_id, agent_id, '
                "daily_message_limit, monthly_token_limit, allowed_tools, expires_at "
                'from "grant" order by created_at, id'
            )
        )
        .mappings()
        .all()
    )
    groups: dict[tuple, list] = defaultdict(list)
    for row in rows:
        subject = row["user_id"] if row["subject_type"] == "user" else row["group_id"]
        groups[(row["subject_type"], subject, row["agent_id"])].append(row)

    for group_rows in groups.values():
        if len(group_rows) < 2:
            continue
        tools: list[str] | None = []
        for row in group_rows:
            if row["allowed_tools"] is None:
                tools = None
                break
            tools = sorted(set(tools or []) | set(row["allowed_tools"]))

        def widest(values: list[int | None]) -> int | None:
            if any(value is None for value in values):
                return None
            return max(value for value in values if value is not None)

        expiries = [row["expires_at"] for row in group_rows if row["expires_at"]]
        conn.execute(
            sa.text(
                'update "grant" set daily_message_limit = :daily, '
                "monthly_token_limit = :monthly, allowed_tools = cast(:tools as jsonb), "
                "expires_at = :expires where id = :id"
            ),
            {
                "daily": widest([row["daily_message_limit"] for row in group_rows]),
                "monthly": widest([row["monthly_token_limit"] for row in group_rows]),
                "tools": json.dumps(tools) if tools is not None else None,
                "expires": max(expiries) if expiries else None,
                "id": group_rows[0]["id"],
            },
        )
        for row in group_rows[1:]:
            conn.execute(
                sa.text('delete from "grant" where id = :id'), {"id": row["id"]}
            )


def upgrade() -> None:
    _merge_duplicates()
    op.create_index(
        "uq_grant_user_agent",
        "grant",
        ["user_id", "agent_id"],
        unique=True,
        postgresql_where=sa.text("subject_type = 'user'"),
    )
    op.create_index(
        "uq_grant_group_agent",
        "grant",
        ["group_id", "agent_id"],
        unique=True,
        postgresql_where=sa.text("subject_type = 'group'"),
    )


def downgrade() -> None:
    op.drop_index("uq_grant_group_agent", table_name="grant")
    op.drop_index("uq_grant_user_agent", table_name="grant")
