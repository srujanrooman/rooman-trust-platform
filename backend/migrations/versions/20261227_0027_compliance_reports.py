"""Compliance report tables.

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-27
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None

TENANT_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    op.create_table(
        "compliance_report",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("framework", sa.String(32), nullable=False),
        sa.Column("framework_version", sa.String(32), nullable=False),
        sa.Column("report_format", sa.String(16), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="generating"),
        sa.Column(
            "filters_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("date_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("date_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("row_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("content_bytes", sa.LargeBinary(), nullable=True),
        sa.Column("content_type", sa.String(64), nullable=True),
        sa.Column("generated_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("download_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_compliance_report_tenant"),
        sa.ForeignKeyConstraint(
            ["generated_by"], ["app_user.id"], name="fk_compliance_report_user"
        ),
    )
    op.create_index("ix_compliance_report_tenant_id", "compliance_report", ["tenant_id"])
    op.create_index("ix_compliance_report_framework", "compliance_report", ["framework"])
    op.create_index("ix_compliance_report_status", "compliance_report", ["status"])
    op.create_index("ix_compliance_report_generated_at", "compliance_report", ["generated_at"])

    op.execute("ALTER TABLE compliance_report ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE compliance_report FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY compliance_report_select ON compliance_report FOR SELECT "
        f"USING (tenant_id = {TENANT_CTX})"
    )
    op.execute(
        f"CREATE POLICY compliance_report_write ON compliance_report FOR ALL "
        f"USING (tenant_id = {TENANT_CTX}) "
        f"WITH CHECK (tenant_id = {TENANT_CTX})"
    )

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON compliance_report TO trust_app")


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS compliance_report_write ON compliance_report")
    op.execute("DROP POLICY IF EXISTS compliance_report_select ON compliance_report")
    op.execute("ALTER TABLE compliance_report DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_compliance_report_generated_at", table_name="compliance_report")
    op.drop_index("ix_compliance_report_status", table_name="compliance_report")
    op.drop_index("ix_compliance_report_framework", table_name="compliance_report")
    op.drop_index("ix_compliance_report_tenant_id", table_name="compliance_report")
    op.drop_table("compliance_report")
