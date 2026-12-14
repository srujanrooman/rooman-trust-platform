"""Vendors Slice 3: enterprise lifecycle, due diligence, configurable risk, remediations & incidents.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-21
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "vendor",
        sa.Column("entity_type", sa.String(20), nullable=False, server_default="organization"),
    )
    op.add_column(
        "vendor",
        sa.Column(
            "tags",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column("vendor", sa.Column("owner_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column(
        "vendor",
        sa.Column("reassessment_interval_days", sa.Integer(), nullable=False, server_default="365"),
    )
    op.add_column("vendor", sa.Column("next_reassessment_on", sa.Date(), nullable=True))
    op.add_column("vendor", sa.Column("offboarded_at", sa.DateTime(timezone=True), nullable=True))

    op.add_column(
        "risk_assessment",
        sa.Column("likelihood", sa.Integer(), nullable=False, server_default="3"),
    )
    op.add_column(
        "risk_assessment",
        sa.Column("impact", sa.Integer(), nullable=False, server_default="3"),
    )
    op.add_column(
        "risk_assessment",
        sa.Column("inherent_score", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "risk_assessment",
        sa.Column("residual_score", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "risk_assessment",
        sa.Column(
            "category_scores",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.add_column(
        "risk_assessment",
        sa.Column("accepted_by", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "risk_assessment",
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "risk_assessment",
        sa.Column("acceptance_justification", sa.String(1000), nullable=True),
    )

    op.create_table(
        "vendor_risk_config",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenant.id"),
            nullable=False,
            unique=True,
        ),
        sa.Column("security_weight", sa.Float(), nullable=False, server_default="0.30"),
        sa.Column("privacy_weight", sa.Float(), nullable=False, server_default="0.25"),
        sa.Column("legal_weight", sa.Float(), nullable=False, server_default="0.15"),
        sa.Column("financial_weight", sa.Float(), nullable=False, server_default="0.15"),
        sa.Column("operational_weight", sa.Float(), nullable=False, server_default="0.15"),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    op.create_table(
        "vendor_due_diligence_assessment",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenant.id"),
            nullable=False,
        ),
        sa.Column(
            "vendor_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("vendor.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("domain", sa.String(32), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("form_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("submission_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="assigned"),
        sa.Column("version_no", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("due_on", sa.Date(), nullable=True),
        sa.Column("reviewer_comment", sa.String(1000), nullable=True),
        sa.Column("reviewed_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    op.create_table(
        "vendor_remediation_task",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenant.id"),
            nullable=False,
        ),
        sa.Column(
            "vendor_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("vendor.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("category", sa.String(32), nullable=False, server_default="security"),
        sa.Column("severity", sa.String(16), nullable=False, server_default="medium"),
        sa.Column("status", sa.String(24), nullable=False, server_default="open"),
        sa.Column("owner_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("due_on", sa.Date(), nullable=True),
        sa.Column("mitigation_note", sa.String(1000), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    op.create_table(
        "vendor_incident",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenant.id"),
            nullable=False,
        ),
        sa.Column(
            "vendor_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("vendor.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False, server_default="medium"),
        sa.Column("status", sa.String(24), nullable=False, server_default="open"),
        sa.Column("sla_breach", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("summary", sa.String(2000), nullable=True),
        sa.Column("reported_on", sa.Date(), nullable=False, server_default=sa.func.current_date()),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    op.execute("ALTER TABLE vendor DROP CONSTRAINT IF EXISTS ck_vendor_ck_vendor_status")
    op.execute(
        "ALTER TABLE vendor ADD CONSTRAINT ck_vendor_ck_vendor_status "
        "CHECK (status in ('draft','invited','onboarding','submitted','in_review','under_review',"
        "'changes_requested','approved','active','rejected','suspended','offboarded','terminated','archived'))"
    )
    op.execute("ALTER TABLE vendor DROP CONSTRAINT IF EXISTS ck_vendor_ck_vendor_risk_tier")
    op.execute(
        "ALTER TABLE vendor ADD CONSTRAINT ck_vendor_ck_vendor_risk_tier "
        "CHECK (risk_tier in ('low','medium','high','critical'))"
    )
    op.execute("GRANT UPDATE ON risk_assessment TO trust_app")
    op.execute("GRANT DELETE ON vendor_contact TO trust_app")

    for tbl in (
        "vendor_risk_config",
        "vendor_due_diligence_assessment",
        "vendor_remediation_task",
        "vendor_incident",
    ):
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {tbl} TO trust_app")
        op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {tbl} "
            "USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid) "
            "WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)"
        )


def downgrade() -> None:
    op.execute("REVOKE DELETE ON vendor_contact FROM trust_app")
    op.execute("REVOKE UPDATE ON risk_assessment FROM trust_app")

    for tbl in (
        "vendor_incident",
        "vendor_remediation_task",
        "vendor_due_diligence_assessment",
        "vendor_risk_config",
    ):
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {tbl}")
        op.drop_table(tbl)

    for col in (
        "acceptance_justification",
        "accepted_at",
        "accepted_by",
        "category_scores",
        "residual_score",
        "inherent_score",
        "impact",
        "likelihood",
    ):
        op.drop_column("risk_assessment", col)

    for col in (
        "offboarded_at",
        "next_reassessment_on",
        "reassessment_interval_days",
        "owner_id",
        "tags",
        "entity_type",
    ):
        op.drop_column("vendor", col)
