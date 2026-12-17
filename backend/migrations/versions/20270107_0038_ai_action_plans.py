"""AI action plans, plan steps and append-only activity ledger.

Revision ID: 0038
Revises: 0037
Create Date: 2027-01-04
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

NEW_PERMISSIONS = [
    ("ai.plan.create", "Propose AI action plans"),
    ("ai.plan.read", "Read AI action plans and the AI activity ledger"),
    ("ai.plan.decide", "Approve, reject, or execute AI action plans (human only)"),
]
_ALL = ["ai.plan.create", "ai.plan.read", "ai.plan.decide"]
ROLE_PERM_ADDS = [
    ("tenant_admin", _ALL),
    ("compliance_officer", _ALL),
    ("procurement_manager", _ALL),
    ("auditor", ["ai.plan.read"]),
]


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
        "ai_plan",
        sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", _UUID, nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("goal", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="proposed"),
        sa.Column("proposed_by_kind", sa.String(10), nullable=False, server_default="human"),
        sa.Column("agent_key", sa.String(80), nullable=True),
        sa.Column("requested_by", _UUID, nullable=False),
        sa.Column("decided_by", _UUID, nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_reason", sa.String(1000), nullable=True),
        sa.Column("source_job_id", _UUID, nullable=True),
        sa.Column("envelope", postgresql.JSONB(), nullable=False),
        sa.Column("correlation_id", sa.String(80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_ai_plan_tenant"),
        sa.ForeignKeyConstraint(["requested_by"], ["app_user.id"], name="fk_ai_plan_requested_by"),
        sa.ForeignKeyConstraint(["decided_by"], ["app_user.id"], name="fk_ai_plan_decided_by"),
        sa.CheckConstraint(
            "status IN ('proposed','approved','rejected','cancelled','executing',"
            "'verified','partial','failed')",
            name="ck_ai_plan_status",
        ),
        sa.CheckConstraint("proposed_by_kind IN ('human','ai')", name="ck_ai_plan_proposer"),
    )
    op.create_index("ix_ai_plan_tenant_status", "ai_plan", ["tenant_id", "status"])

    op.create_table(
        "ai_plan_step",
        sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", _UUID, nullable=False),
        sa.Column("plan_id", _UUID, nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("tool_key", sa.String(80), nullable=False),
        sa.Column("tier", sa.Integer(), nullable=False),
        sa.Column("args", postgresql.JSONB(), nullable=False),
        sa.Column("rationale", sa.String(1000), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("result", postgresql.JSONB(), nullable=True),
        sa.Column("error", sa.String(1000), nullable=True),
        sa.Column("verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_ai_plan_step_tenant"),
        sa.ForeignKeyConstraint(["plan_id"], ["ai_plan.id"], name="fk_ai_plan_step_plan"),
        sa.UniqueConstraint("plan_id", "seq", name="uq_ai_plan_step_seq"),
        sa.CheckConstraint("tier BETWEEN 2 AND 3", name="ck_ai_plan_step_tier"),
        sa.CheckConstraint(
            "status IN ('pending','succeeded','failed','skipped')", name="ck_ai_plan_step_status"
        ),
    )
    op.create_index("ix_ai_plan_step_plan", "ai_plan_step", ["plan_id"])

    op.create_table(
        "ai_plan_event",
        sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", _UUID, nullable=False),
        sa.Column("plan_id", _UUID, nullable=False),
        sa.Column("step_id", _UUID, nullable=True),
        sa.Column("event", sa.String(40), nullable=False),
        sa.Column("actor_kind", sa.String(10), nullable=False),
        sa.Column("actor_id", _UUID, nullable=True),
        sa.Column("detail", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_ai_plan_event_tenant"),
        sa.ForeignKeyConstraint(["plan_id"], ["ai_plan.id"], name="fk_ai_plan_event_plan"),
    )
    op.create_index("ix_ai_plan_event_plan", "ai_plan_event", ["plan_id", "created_at"])

    for t in ("ai_plan", "ai_plan_step", "ai_plan_event"):
        _rls(t)
    op.execute("GRANT SELECT, INSERT, UPDATE ON ai_plan TO trust_app")
    op.execute("GRANT SELECT, INSERT, UPDATE ON ai_plan_step TO trust_app")
    # Ledger is append-only: no UPDATE/DELETE for the runtime role.
    op.execute("GRANT SELECT, INSERT ON ai_plan_event TO trust_app")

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
    for role_key, perm_keys in ROLE_PERM_ADDS:
        for perm_key in perm_keys:
            op.execute(
                sa.text(
                    "DELETE FROM role_permission WHERE permission_key = :p "
                    "AND role_id IN (SELECT id FROM role WHERE key = :r AND tenant_id IS NULL)"
                ).bindparams(r=role_key, p=perm_key)
            )
    for key, _ in NEW_PERMISSIONS:
        op.execute(
            sa.text("DELETE FROM role_permission WHERE permission_key = :k").bindparams(k=key)
        )
        op.execute(sa.text("DELETE FROM permission WHERE key = :k").bindparams(k=key))
    for t in ("ai_plan_event", "ai_plan_step", "ai_plan"):
        op.execute(f"DROP POLICY IF EXISTS {t}_write ON {t}")
        op.execute(f"DROP POLICY IF EXISTS {t}_select ON {t}")
    op.drop_table("ai_plan_event")
    op.drop_table("ai_plan_step")
    op.drop_table("ai_plan")
