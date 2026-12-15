"""Standalone tenant document library.

Revision ID: 0021
Revises: 0020
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def _id():
    return sa.Column("id", pg.UUID(as_uuid=True), primary_key=True)


def _tenant():
    return sa.Column("tenant_id", pg.UUID(as_uuid=True), sa.ForeignKey("tenant.id"), nullable=False)


def upgrade() -> None:
    op.create_table(
        "library_folder",
        _id(),
        _tenant(),
        sa.Column("owner_id", pg.UUID(as_uuid=True), sa.ForeignKey("app_user.id"), nullable=False),
        sa.Column("parent_id", pg.UUID(as_uuid=True)),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_library_folder_tenant_id", "library_folder", ["tenant_id"])
    op.create_index("ix_library_folder_parent_id", "library_folder", ["parent_id"])
    op.create_table(
        "library_document",
        _id(),
        _tenant(),
        sa.Column("folder_id", pg.UUID(as_uuid=True)),
        sa.Column("owner_id", pg.UUID(as_uuid=True), sa.ForeignKey("app_user.id"), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.String(1000)),
        sa.Column("tags", pg.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("current_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_library_document_tenant_id", "library_document", ["tenant_id"])
    op.create_index("ix_library_document_folder_id", "library_document", ["folder_id"])
    op.create_table(
        "library_version",
        _id(),
        _tenant(),
        sa.Column(
            "document_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("library_document.id"),
            nullable=False,
        ),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("storage_key", sa.String(300), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("content_type", sa.String(100), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column(
            "created_by", pg.UUID(as_uuid=True), sa.ForeignKey("app_user.id"), nullable=False
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("document_id", "version_no", name="uq_library_version_number"),
    )
    op.create_table(
        "library_share",
        _id(),
        _tenant(),
        sa.Column(
            "document_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("library_document.id"),
            nullable=False,
        ),
        sa.Column("user_id", pg.UUID(as_uuid=True), sa.ForeignKey("app_user.id"), nullable=False),
        sa.Column("permission", sa.String(10), nullable=False),
        sa.UniqueConstraint("document_id", "user_id", name="uq_library_share_user"),
    )
    for table in ("library_folder", "library_document", "library_version", "library_share"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)"
        )
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO trust_app")
    for key, description in (
        ("document.read", "Read library documents"),
        ("document.write", "Manage library documents"),
        ("document.share", "Share library documents"),
    ):
        op.execute(
            sa.text("INSERT INTO permission (key, description) VALUES (:k, :d)").bindparams(
                k=key, d=description
            )
        )
    for key in ("document.read", "document.write", "document.share"):
        op.execute(
            sa.text(
                "INSERT INTO role_permission (role_id, permission_key) SELECT id, :k FROM role WHERE tenant_id IS NULL AND key = 'tenant_admin'"
            ).bindparams(k=key)
        )
    op.execute(
        "INSERT INTO role_permission (role_id, permission_key) SELECT id, 'document.read' FROM role WHERE tenant_id IS NULL AND key IN ('employee', 'auditor', 'compliance_officer', 'procurement_manager', 'contract_approver')"
    )
    op.execute(
        "INSERT INTO role_permission (role_id, permission_key) SELECT id, 'document.write' FROM role WHERE tenant_id IS NULL AND key IN ('employee', 'compliance_officer', 'procurement_manager')"
    )


def downgrade() -> None:
    op.execute("DELETE FROM role_permission WHERE permission_key LIKE 'document.%'")
    op.execute("DELETE FROM permission WHERE key LIKE 'document.%'")
    for table in ("library_share", "library_version", "library_document", "library_folder"):
        op.drop_table(table)
