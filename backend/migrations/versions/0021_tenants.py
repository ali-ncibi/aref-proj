"""Add tenants and row-level security

One company is one tenant. Every row that belongs to a company carries a
tenant_id, and a database policy hides other tenants' rows from the app role.
Existing rows move to one default tenant, so nothing is lost.

Revision ID: 0021_tenants
Revises: 0020_drop_license
Create Date: 2026-12-14
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0021_tenants"
down_revision: str | None = "0020_drop_license"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The policy of every tenant table: the row belongs to the current tenant, or a
# platform job is running. Fail closed when no tenant is set.
SCOPE = (
    "tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid "
    "OR current_setting('app.platform', true) = 'on'"
)

# Tables that carry a tenant and a plain policy.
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
)

TENANT_TABLES = "ARRAY[" + ", ".join(f"'{name}'" for name in TABLES) + "]::text[]"

# Old global uniques that become per-tenant indexes.
RENAMED_UNIQUES = (
    ("group", "group_name_key", "uq_group_name_tenant", "name"),
    ("knowledge_base", "knowledge_base_name_key", "uq_knowledge_base_name_tenant", "name"),
    ("mcp_server", "mcp_server_name_key", "uq_mcp_server_name_tenant", "name"),
    ("connector_app", "connector_app_kind_key", "uq_connector_app_kind_tenant", "kind"),
)


def upgrade() -> None:
    # 1. The tenant and its email domains.
    op.execute(
        """
        CREATE TABLE tenant (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            slug text NOT NULL,
            name text NOT NULL DEFAULT '',
            status text NOT NULL DEFAULT 'active',
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            limit_users integer,
            limit_storage_bytes bigint,
            limit_monthly_tokens bigint,
            limit_daily_messages integer,
            limit_agents integer,
            limit_knowledge_bases integer,
            oidc_issuer text NOT NULL DEFAULT '',
            oidc_client_id text NOT NULL DEFAULT '',
            oidc_client_secret_encrypted text,
            oidc_redirect_url text NOT NULL DEFAULT '',
            oidc_admin_group text NOT NULL DEFAULT '',
            oidc_scope text NOT NULL DEFAULT 'openid email profile',
            CONSTRAINT ck_tenant_status CHECK (status IN ('active', 'disabled'))
        )
        """
    )
    op.execute("CREATE UNIQUE INDEX uq_tenant_slug ON tenant (slug)")
    op.execute(
        """
        CREATE TABLE tenant_domain (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL,
            domain text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT fk_tenant_domain_tenant FOREIGN KEY (tenant_id)
                REFERENCES tenant (id) ON DELETE CASCADE
        )
        """
    )
    op.execute("CREATE UNIQUE INDEX uq_tenant_domain_domain ON tenant_domain (domain)")
    op.execute("CREATE INDEX ix_tenant_domain_tenant_id ON tenant_domain (tenant_id)")

    # 2. One default tenant, and one domain row per email domain in use.
    op.execute("INSERT INTO tenant (slug, name) VALUES ('default', 'Default')")
    op.execute(
        """
        INSERT INTO tenant_domain (tenant_id, domain)
        SELECT t.id, lower(split_part(u.email, '@', 2))
        FROM "user" u
        CROSS JOIN (SELECT id FROM tenant WHERE slug = 'default') t
        WHERE split_part(u.email, '@', 2) <> ''
        GROUP BY t.id, lower(split_part(u.email, '@', 2))
        ON CONFLICT (domain) DO NOTHING
        """
    )

    # 3. A tenant column, backfill, index and policy on every owned table.
    op.execute(
        f"""
        DO $do$
        DECLARE
            tid uuid;
            t text;
            tables text[] := {TENANT_TABLES};
            scope text := $s$ {SCOPE} $s$;
        BEGIN
            SELECT id INTO tid FROM tenant WHERE slug = 'default';
            FOREACH t IN ARRAY tables LOOP
                EXECUTE format('ALTER TABLE %I ADD COLUMN tenant_id uuid', t);
                EXECUTE format('UPDATE %I SET tenant_id = %L', t, tid);
                EXECUTE format(
                    'ALTER TABLE %I ALTER COLUMN tenant_id SET DEFAULT '
                    'NULLIF(current_setting(''app.tenant_id'', true), '''')::uuid',
                    t
                );
                EXECUTE format('ALTER TABLE %I ALTER COLUMN tenant_id SET NOT NULL', t);
                EXECUTE format(
                    'ALTER TABLE %I ADD CONSTRAINT fk_%s_tenant FOREIGN KEY (tenant_id) '
                    'REFERENCES tenant (id) ON DELETE CASCADE',
                    t, t
                );
                EXECUTE format('CREATE INDEX ix_%s_tenant_id ON %I (tenant_id)', t, t);
                EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
                EXECUTE format(
                    'CREATE POLICY tenant_isolation ON %I USING (%s) WITH CHECK (%s)',
                    t, scope, scope
                );
            END LOOP;
        END $do$
        """
    )

    # 4. The user table: null tenant only for a platform admin.
    op.execute(
        """
        ALTER TABLE "user" ADD COLUMN tenant_id uuid;
        UPDATE "user" SET tenant_id = (SELECT id FROM tenant WHERE slug = 'default');
        ALTER TABLE "user" ALTER COLUMN tenant_id SET DEFAULT
            NULLIF(current_setting('app.tenant_id', true), '')::uuid;
        ALTER TABLE "user" ADD CONSTRAINT fk_user_tenant FOREIGN KEY (tenant_id)
            REFERENCES tenant (id) ON DELETE CASCADE;
        CREATE INDEX ix_user_tenant_id ON "user" (tenant_id)
        """
    )
    op.execute(
        'ALTER TABLE "user" ADD COLUMN is_platform_admin boolean NOT NULL DEFAULT false'
    )
    op.execute('ALTER TABLE "user" DROP CONSTRAINT user_email_key')
    op.execute('ALTER TABLE "user" DROP CONSTRAINT user_external_id_key')
    op.execute('CREATE UNIQUE INDEX uq_user_email_tenant ON "user" (tenant_id, email)')
    op.execute(
        'CREATE UNIQUE INDEX uq_user_external_tenant ON "user" (tenant_id, external_id)'
    )
    op.execute('ALTER TABLE "user" ENABLE ROW LEVEL SECURITY')
    op.execute(
        f"""
        CREATE POLICY tenant_isolation ON "user"
        USING ({SCOPE} OR current_setting('app.auth', true) = 'on')
        WITH CHECK ({SCOPE} OR current_setting('app.auth', true) = 'on')
        """
    )

    # 5. The tenant tables themselves: visible to their tenant, a platform job
    #    and the sign-in lookup.
    op.execute(
        """
        ALTER TABLE tenant ENABLE ROW LEVEL SECURITY;
        CREATE POLICY tenant_isolation ON tenant
        USING (
            id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
            OR current_setting('app.platform', true) = 'on'
            OR current_setting('app.auth', true) = 'on'
        )
        WITH CHECK (
            id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
            OR current_setting('app.platform', true) = 'on'
            OR current_setting('app.auth', true) = 'on'
        )
        """
    )
    op.execute(
        f"""
        ALTER TABLE tenant_domain ENABLE ROW LEVEL SECURITY;
        CREATE POLICY tenant_isolation ON tenant_domain
        USING ({SCOPE} OR current_setting('app.auth', true) = 'on')
        WITH CHECK ({SCOPE} OR current_setting('app.auth', true) = 'on')
        """
    )

    # 6. Audit rows of a platform action have no tenant.
    op.execute(
        """
        ALTER TABLE audit_event ADD COLUMN tenant_id uuid;
        UPDATE audit_event SET tenant_id = (SELECT id FROM tenant WHERE slug = 'default');
        ALTER TABLE audit_event ALTER COLUMN tenant_id SET DEFAULT
            NULLIF(current_setting('app.tenant_id', true), '')::uuid;
        ALTER TABLE audit_event ADD CONSTRAINT fk_audit_event_tenant FOREIGN KEY (tenant_id)
            REFERENCES tenant (id) ON DELETE CASCADE;
        CREATE INDEX ix_audit_event_tenant_id ON audit_event (tenant_id);
        ALTER TABLE audit_event ENABLE ROW LEVEL SECURITY;
        """
    )
    op.execute(
        f"""
        CREATE POLICY tenant_isolation ON audit_event
        USING ({SCOPE})
        WITH CHECK ({SCOPE})
        """
    )

    # 7. Names are unique inside a tenant, not across the instance.
    for table, old, new, column in RENAMED_UNIQUES:
        op.execute(f'ALTER TABLE "{table}" DROP CONSTRAINT {old}')
        op.execute(f'CREATE UNIQUE INDEX {new} ON "{table}" (tenant_id, {column})')

    # 8. The app role. It owns nothing, so row-level security applies to it.
    op.execute(
        """
        DO $do$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aref_app') THEN
                CREATE ROLE aref_app NOLOGIN NOSUPERUSER NOBYPASSRLS;
            END IF;
        END $do$
        """
    )
    op.execute(
        """
        DO $do$
        BEGIN
            EXECUTE format('GRANT aref_app TO %I', current_user);
        EXCEPTION WHEN duplicate_object THEN NULL;
        END $do$
        """
    )
    op.execute("GRANT USAGE ON SCHEMA public TO aref_app")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO aref_app")
    op.execute(
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO aref_app"
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON audit_event")
    op.execute('DROP POLICY IF EXISTS tenant_isolation ON "user"')
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON tenant")
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON tenant_domain")
    op.execute(
        f"""
        DO $do$
        DECLARE
            t text;
            tables text[] := {TENANT_TABLES};
        BEGIN
            FOREACH t IN ARRAY tables LOOP
                EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
                EXECUTE format('ALTER TABLE %I DROP CONSTRAINT fk_%s_tenant', t, t);
                EXECUTE format('DROP INDEX IF EXISTS ix_%s_tenant_id', t);
                EXECUTE format('ALTER TABLE %I DROP COLUMN tenant_id', t);
            END LOOP;
        END $do$
        """
    )

    for table, old, new, column in RENAMED_UNIQUES:
        op.execute(f'DROP INDEX IF EXISTS {new}')
        op.execute(f'ALTER TABLE "{table}" ADD CONSTRAINT {old} UNIQUE ({column})')

    op.execute('DROP INDEX IF EXISTS uq_user_external_tenant')
    op.execute('DROP INDEX IF EXISTS uq_user_email_tenant')
    op.execute('ALTER TABLE "user" ADD CONSTRAINT user_email_key UNIQUE (email)')
    op.execute('ALTER TABLE "user" ADD CONSTRAINT user_external_id_key UNIQUE (external_id)')
    op.execute('ALTER TABLE "user" DROP COLUMN is_platform_admin')
    op.execute('ALTER TABLE "user" DROP CONSTRAINT fk_user_tenant')
    op.execute('DROP INDEX IF EXISTS ix_user_tenant_id')
    op.execute('ALTER TABLE "user" DROP COLUMN tenant_id')

    op.execute("ALTER TABLE audit_event DROP CONSTRAINT fk_audit_event_tenant")
    op.execute("DROP INDEX IF EXISTS ix_audit_event_tenant_id")
    op.execute("ALTER TABLE audit_event DROP COLUMN tenant_id")

    op.execute("DROP TABLE IF EXISTS tenant_domain")
    op.execute("DROP TABLE IF EXISTS tenant")
