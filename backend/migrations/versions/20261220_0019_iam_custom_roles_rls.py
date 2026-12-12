"""IAM Slice 1: enable custom tenant role CRUD and RLS policies on role & role_permission.

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-20
"""

from __future__ import annotations

from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None

TENANT_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON role, role_permission TO trust_app")

    op.execute("ALTER TABLE role ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE role FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY role_select ON role FOR SELECT "
        f"USING (tenant_id IS NULL OR tenant_id = {TENANT_CTX})"
    )
    op.execute(
        f"CREATE POLICY role_write ON role FOR ALL "
        f"USING (tenant_id IS NOT NULL AND tenant_id = {TENANT_CTX}) "
        f"WITH CHECK (tenant_id IS NOT NULL AND tenant_id = {TENANT_CTX})"
    )

    op.execute("ALTER TABLE role_permission ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE role_permission FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY role_permission_select ON role_permission FOR SELECT "
        "USING (EXISTS (SELECT 1 FROM role r WHERE r.id = role_permission.role_id "
        "AND (r.tenant_id IS NULL OR r.tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)))"
    )
    op.execute(
        "CREATE POLICY role_permission_write ON role_permission FOR ALL "
        "USING (EXISTS (SELECT 1 FROM role r WHERE r.id = role_permission.role_id "
        "AND r.tenant_id IS NOT NULL AND r.tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)) "
        "WITH CHECK (EXISTS (SELECT 1 FROM role r WHERE r.id = role_permission.role_id "
        "AND r.tenant_id IS NOT NULL AND r.tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid))"
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS role_permission_write ON role_permission")
    op.execute("DROP POLICY IF EXISTS role_permission_select ON role_permission")
    op.execute("ALTER TABLE role_permission DISABLE ROW LEVEL SECURITY")
    op.execute("DROP POLICY IF EXISTS role_write ON role")
    op.execute("DROP POLICY IF EXISTS role_select ON role")
    op.execute("ALTER TABLE role DISABLE ROW LEVEL SECURITY")
    op.execute("REVOKE INSERT, UPDATE, DELETE ON role, role_permission FROM trust_app")
