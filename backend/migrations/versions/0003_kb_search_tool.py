"""Give existing agents the search tool that now gates knowledge search.

Revision ID: 0003_kb_search_tool
Revises: 0002_agent_delete_rules
Create Date: 2026-12-09
"""

from alembic import op

revision = "0003_kb_search_tool"
down_revision = "0002_agent_delete_rules"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Knowledge search used to run whenever scopes existed. It is now a tool,
    # so every version with scopes keeps the ability to search.
    op.execute(
        """
        insert into agent_tool (id, agent_version_id, name, kind, config)
        select gen_random_uuid(), v.agent_version_id, 'search_knowledge_base',
               'builtin', '{}'::jsonb
        from (select distinct agent_version_id from agent_knowledge_base) v
        where not exists (
            select 1 from agent_tool t
            where t.agent_version_id = v.agent_version_id
              and t.name = 'search_knowledge_base'
        )
        """
    )


def downgrade() -> None:
    op.execute("delete from agent_tool where name = 'search_knowledge_base'")
