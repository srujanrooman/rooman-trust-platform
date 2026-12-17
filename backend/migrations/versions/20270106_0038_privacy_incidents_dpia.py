"""Privacy incidents (breach register) and data protection impact assessments.

Revision ID: 0038
Revises: 0037
Create Date: 2027-01-06
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None

TENANT_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
_UUID = postgresql.UUID(as_uuid=True)
_PERMS = ["privacy.incident.manage", "privacy.dpia.manage", "privacy.decision.sign"]
NEW_PERMISSIONS = [
    ("privacy.incident.manage", "Report, assess and close privacy incidents"),
    ("privacy.dpia.manage", "Draft and submit data protection impact assessments"),
    (
        "privacy.decision.sign",
        "Sign privacy decisions: incident notification and DPIA approval (human only)",
    ),
]
ROLE_PERM_ADDS = [("compliance_officer", _PERMS)]
TABLES = ("privacy_incident", "privacy_dpia")


def _rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {table}_select ON {table} FOR SELECT USING (tenant_id = {TENANT_CTX})"
    )
    op.execute(
        f"CREATE POLICY {table}_write ON {table} FOR ALL "
        f"USING (tenant_id = {TENANT_CTX}) WITH CHECK (tenant_id = {TENANT_CTX})"
    )


def upgrade() -> None:
    op.create_table(
        "privacy_incident",
        sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", _UUID, nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("severity", sa.String(10), nullable=False),
        sa.Column("status", sa.String(30), nullable=False, server_default="reported"),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("notification_deadline", sa.DateTime(timezone=True), nullable=False),
        sa.Column("affected_subjects_estimate", sa.Integer(), nullable=True),
        sa.Column(
            "data_categories", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'")
        ),
        sa.Column("processing_record_id", _UUID, nullable=True),
        sa.Column("decision_by", _UUID, nullable=True),
        sa.Column("decision_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_reason", sa.String(1000), nullable=True),
        sa.Column("notified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notification_ref", sa.String(300), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reported_by", _UUID, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_privacy_incident_tenant"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "processing_record_id"],
            ["processing_record.tenant_id", "processing_record.id"],
            name="fk_privacy_incident_record",
        ),
        sa.ForeignKeyConstraint(["reported_by"], ["app_user.id"], name="fk_privacy_incident_rep"),
        sa.ForeignKeyConstraint(["decision_by"], ["app_user.id"], name="fk_privacy_incident_dec"),
        sa.CheckConstraint(
            "severity IN ('low','medium','high','critical')", name="ck_privacy_incident_severity"
        ),
        sa.CheckConstraint(
            "status IN ('reported','assessing','notification_required',"
            "'no_notification_required','notified','closed')",
            name="ck_privacy_incident_status",
        ),
        sa.CheckConstraint(
            "affected_subjects_estimate IS NULL OR affected_subjects_estimate >= 0",
            name="ck_privacy_incident_affected",
        ),
        sa.CheckConstraint(
            "status NOT IN ('notification_required','no_notification_required','notified') "
            "OR (decision_by IS NOT NULL AND decision_at IS NOT NULL)",
            name="ck_privacy_incident_decision",
        ),
        sa.CheckConstraint(
            "status <> 'notified' OR (notified_at IS NOT NULL AND notification_ref IS NOT NULL)",
            name="ck_privacy_incident_notified",
        ),
    )
    op.create_index("ix_privacy_incident_status", "privacy_incident", ["tenant_id", "status"])

    op.create_table(
        "privacy_dpia",
        sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", _UUID, nullable=False),
        sa.Column("processing_record_id", _UUID, nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="draft"),
        sa.Column("origin", sa.String(10), nullable=False),
        sa.Column("screening", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("risks", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("residual_risk", sa.String(10), nullable=True),
        sa.Column("conclusion", sa.Text(), nullable=True),
        sa.Column("created_by", _UUID, nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_by", _UUID, nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_reason", sa.String(1000), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_privacy_dpia_tenant"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "processing_record_id"],
            ["processing_record.tenant_id", "processing_record.id"],
            name="fk_privacy_dpia_record",
        ),
        sa.ForeignKeyConstraint(["created_by"], ["app_user.id"], name="fk_privacy_dpia_creator"),
        sa.ForeignKeyConstraint(["decided_by"], ["app_user.id"], name="fk_privacy_dpia_decider"),
        sa.CheckConstraint(
            "status IN ('draft','submitted','approved','rejected')", name="ck_privacy_dpia_status"
        ),
        sa.CheckConstraint("origin IN ('human','ai')", name="ck_privacy_dpia_origin"),
        sa.CheckConstraint(
            "residual_risk IS NULL OR residual_risk IN ('low','medium','high')",
            name="ck_privacy_dpia_residual",
        ),
        sa.CheckConstraint(
            "status NOT IN ('approved','rejected') "
            "OR (decided_by IS NOT NULL AND decided_at IS NOT NULL)",
            name="ck_privacy_dpia_decision",
        ),
    )
    op.create_index(
        "uq_privacy_dpia_open_per_record",
        "privacy_dpia",
        ["tenant_id", "processing_record_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('draft','submitted')"),
    )

    for t in TABLES:
        _rls(t)
        op.execute(f"GRANT SELECT, INSERT, UPDATE ON {t} TO trust_app")

    for key, desc in NEW_PERMISSIONS:
        op.execute(
            sa.text(
                "INSERT INTO permission (key, description) VALUES (:k, :d) ON CONFLICT DO NOTHING"
            ).bindparams(k=key, d=desc)
        )
    for role_key, perm_keys in ROLE_PERM_ADDS:
        for perm_key in perm_keys:
            op.execute(
                sa.text(
                    "INSERT INTO role_permission (role_id, permission_key) "
                    "SELECT id, :p FROM role WHERE key = :r AND tenant_id IS NULL "
                    "ON CONFLICT DO NOTHING"
                ).bindparams(r=role_key, p=perm_key)
            )


def downgrade() -> None:
    for key, _ in NEW_PERMISSIONS:
        op.execute(
            sa.text("DELETE FROM role_permission WHERE permission_key = :k").bindparams(k=key)
        )
        op.execute(sa.text("DELETE FROM permission WHERE key = :k").bindparams(k=key))
    for t in reversed(TABLES):
        op.execute(f"DROP POLICY IF EXISTS {t}_write ON {t}")
        op.execute(f"DROP POLICY IF EXISTS {t}_select ON {t}")
        op.drop_table(t)
