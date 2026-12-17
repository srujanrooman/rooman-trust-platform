"""GRC framework catalogue, requirements and control-to-requirement mappings.

Revision ID: 0039
Revises: 0038
Create Date: 2027-01-05
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None

TENANT_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
_UUID = postgresql.UUID(as_uuid=True)

NEW_PERMISSIONS = [
    ("grc.mapping.decide", "Approve or reject control-to-requirement mappings (human only)"),
]
ROLE_PERM_ADDS = [("compliance_officer", ["grc.mapping.decide"])]
TABLES = ("grc_framework", "grc_requirement", "grc_control_mapping")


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
        "grc_framework",
        sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", _UUID, nullable=False),
        sa.Column("key", sa.String(80), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("version", sa.String(40), nullable=False),
        sa.Column("source", sa.String(10), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="active"),
        sa.Column("evidence_max_age_days", sa.Integer(), nullable=False, server_default="365"),
        sa.Column("created_by", _UUID, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_grc_framework_tenant"),
        sa.ForeignKeyConstraint(["created_by"], ["app_user.id"], name="fk_grc_framework_creator"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_grc_framework_tenant_id"),
        sa.UniqueConstraint("tenant_id", "key", "version", name="uq_grc_framework_key_version"),
        sa.CheckConstraint("source IN ('builtin','custom')", name="ck_grc_framework_source"),
        sa.CheckConstraint("status IN ('active','retired')", name="ck_grc_framework_status"),
        sa.CheckConstraint(
            "evidence_max_age_days BETWEEN 1 AND 3650", name="ck_grc_framework_max_age"
        ),
    )
    op.create_table(
        "grc_requirement",
        sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", _UUID, nullable=False),
        sa.Column("framework_id", _UUID, nullable=False),
        sa.Column("ref", sa.String(80), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("category", sa.String(100), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["tenant_id", "framework_id"],
            ["grc_framework.tenant_id", "grc_framework.id"],
            name="fk_grc_requirement_framework",
        ),
        sa.UniqueConstraint("tenant_id", "id", name="uq_grc_requirement_tenant_id"),
        sa.UniqueConstraint("framework_id", "ref", name="uq_grc_requirement_ref"),
    )
    op.create_table(
        "grc_control_mapping",
        sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", _UUID, nullable=False),
        sa.Column("control_id", _UUID, nullable=False),
        sa.Column("requirement_id", _UUID, nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("origin", sa.String(10), nullable=False),
        sa.Column("method", sa.String(60), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("rationale", sa.String(1000), nullable=False),
        sa.Column("created_by", _UUID, nullable=False),
        sa.Column("decided_by", _UUID, nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_reason", sa.String(1000), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["tenant_id", "control_id"],
            ["compliance_control.tenant_id", "compliance_control.id"],
            name="fk_grc_mapping_control",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "requirement_id"],
            ["grc_requirement.tenant_id", "grc_requirement.id"],
            name="fk_grc_mapping_requirement",
        ),
        sa.ForeignKeyConstraint(["created_by"], ["app_user.id"], name="fk_grc_mapping_creator"),
        sa.ForeignKeyConstraint(["decided_by"], ["app_user.id"], name="fk_grc_mapping_decider"),
        sa.UniqueConstraint("control_id", "requirement_id", name="uq_grc_mapping_pair"),
        sa.CheckConstraint(
            "status IN ('suggested','approved','rejected')", name="ck_grc_mapping_status"
        ),
        sa.CheckConstraint("origin IN ('human','ai')", name="ck_grc_mapping_origin"),
        sa.CheckConstraint(
            "(status = 'suggested' AND decided_by IS NULL AND decided_at IS NULL) "
            "OR (status <> 'suggested' AND decided_by IS NOT NULL AND decided_at IS NOT NULL)",
            name="ck_grc_mapping_decision",
        ),
        sa.CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="ck_grc_mapping_confidence",
        ),
    )
    op.create_index("ix_grc_requirement_framework", "grc_requirement", ["framework_id"])
    op.create_index("ix_grc_mapping_control", "grc_control_mapping", ["control_id"])
    op.create_index("ix_grc_mapping_requirement", "grc_control_mapping", ["requirement_id"])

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
