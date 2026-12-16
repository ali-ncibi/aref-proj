"""Make the tenant column default null outside a tenant

The platform scope sets no tenant. The column default must then give NULL, so a
row that belongs to no tenant (an audit event of a platform action, for example)
can be written.

Revision ID: 0023_tenant_default_null
Revises: 0022_tenant_role_login
Create Date: 2026-12-14
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0023_tenant_default_null"
down_revision: str | Sequence[str] | None = "0022_tenant_role_login"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = (
    "group",
    "group_member",
    "provider_config",
    "mcp_server",
    "mcp_tool",
    "knowledge_base",
    "category",
    "document",
    "chunk",
    "agent",
    "agent_version",
    "agent_tool",
    "agent_knowledge_base",
    "grant",
    "conversation",
    "message",
    "conversation_view",
    "run",
    "run_step",
    "usage_event",
    "connector_app",
    "connector",
    "eval_question",
    "eval_run",
    "eval_result",
    "audit_event",
)


def upgrade() -> None:
    for table in TABLES:
        op.execute(
            f'ALTER TABLE "{table}" ALTER COLUMN tenant_id '
            "SET DEFAULT NULLIF(current_setting('app.tenant_id', true), '')::uuid"
        )


def downgrade() -> None:
    for table in TABLES:
        op.execute(
                        f'ALTER TABLE "{table}" ALTER COLUMN tenant_id '
            'SET DEFAULT current_setting(\'app.tenant_id\', true)::uuid'
        )
