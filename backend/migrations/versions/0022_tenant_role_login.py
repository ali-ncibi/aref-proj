"""Let the app role log in

Migration 0021 created ``aref_app`` without a login. The API and the worker
connect as that role, so row-level security applies to them. This migration
gives the role the password from the instance settings.

Revision ID: 0022_tenant_role_login
Revises: 0021_tenants
Create Date: 2026-12-14
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
from sqlalchemy import text

from app.core.config import settings

revision: str = "0022_tenant_role_login"
down_revision: str | Sequence[str] | None = "0021_tenants"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    password = bind.execute(
        text("SELECT quote_literal(:pw)"), {"pw": settings.app_db_password}
    ).scalar_one()
    op.execute(f"ALTER ROLE aref_app LOGIN PASSWORD {password}")
    op.execute("GRANT aref_app TO CURRENT_USER")


def downgrade() -> None:
    op.execute("ALTER ROLE aref_app NOLOGIN")
