"""Billing and subscription management tables.

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-28
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None

TENANT_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    op.create_table(
        "billing_plan",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("plan_key", sa.String(80), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("price_cents", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("currency", sa.String(8), nullable=False, server_default="USD"),
        sa.Column("billing_cycle", sa.String(20), nullable=False, server_default="monthly"),
        sa.Column(
            "features_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("is_public", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_billing_plan_tenant"),
        sa.UniqueConstraint("tenant_id", "plan_key", name="uq_billing_plan_tenant_key"),
    )
    op.create_index("ix_billing_plan_tenant_id", "billing_plan", ["tenant_id"])
    op.create_index("ix_billing_plan_plan_key", "billing_plan", ["plan_key"])
    op.create_index("ix_billing_plan_is_active", "billing_plan", ["is_active"])

    op.execute("ALTER TABLE billing_plan ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE billing_plan FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY billing_plan_select ON billing_plan FOR SELECT "
        f"USING (tenant_id = {TENANT_CTX})"
    )
    op.execute(
        f"CREATE POLICY billing_plan_write ON billing_plan FOR ALL "
        f"USING (tenant_id = {TENANT_CTX}) "
        f"WITH CHECK (tenant_id = {TENANT_CTX})"
    )

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON billing_plan TO trust_app")

    op.create_table(
        "customer_subscription",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("customer_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("plan_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="active"),
        sa.Column("current_period_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("current_period_end", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "cancel_at_period_end", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("canceled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("trial_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("trial_end", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "metadata_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_customer_subscription_tenant"
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"], ["app_user.id"], name="fk_customer_subscription_customer"
        ),
        sa.ForeignKeyConstraint(
            ["plan_id"], ["billing_plan.id"], name="fk_customer_subscription_plan"
        ),
    )
    op.create_index("ix_customer_subscription_tenant_id", "customer_subscription", ["tenant_id"])
    op.create_index(
        "ix_customer_subscription_customer_id", "customer_subscription", ["customer_id"]
    )
    op.create_index("ix_customer_subscription_status", "customer_subscription", ["status"])
    op.create_index("ix_customer_subscription_plan_id", "customer_subscription", ["plan_id"])

    op.execute("ALTER TABLE customer_subscription ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE customer_subscription FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY customer_subscription_select ON customer_subscription FOR SELECT "
        f"USING (tenant_id = {TENANT_CTX})"
    )
    op.execute(
        f"CREATE POLICY customer_subscription_write ON customer_subscription FOR ALL "
        f"USING (tenant_id = {TENANT_CTX}) "
        f"WITH CHECK (tenant_id = {TENANT_CTX})"
    )

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON customer_subscription TO trust_app")

    op.create_table(
        "billing_invoice",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("subscription_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("invoice_number", sa.String(80), nullable=False),
        sa.Column("amount_cents", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("currency", sa.String(8), nullable=False, server_default="USD"),
        sa.Column("status", sa.String(24), nullable=False, server_default="draft"),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "lines_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_billing_invoice_tenant"),
        sa.ForeignKeyConstraint(
            ["subscription_id"],
            ["customer_subscription.id"],
            name="fk_billing_invoice_subscription",
        ),
    )
    op.create_index("ix_billing_invoice_tenant_id", "billing_invoice", ["tenant_id"])
    op.create_index("ix_billing_invoice_subscription_id", "billing_invoice", ["subscription_id"])
    op.create_index("ix_billing_invoice_status", "billing_invoice", ["status"])
    op.create_index("ix_billing_invoice_invoice_number", "billing_invoice", ["invoice_number"])

    op.execute("ALTER TABLE billing_invoice ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE billing_invoice FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY billing_invoice_select ON billing_invoice FOR SELECT "
        f"USING (tenant_id = {TENANT_CTX})"
    )
    op.execute(
        f"CREATE POLICY billing_invoice_write ON billing_invoice FOR ALL "
        f"USING (tenant_id = {TENANT_CTX}) "
        f"WITH CHECK (tenant_id = {TENANT_CTX})"
    )

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON billing_invoice TO trust_app")

    op.create_table(
        "billing_usage_record",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("subscription_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("metric", sa.String(80), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_billing_usage_tenant"),
        sa.ForeignKeyConstraint(
            ["subscription_id"], ["customer_subscription.id"], name="fk_billing_usage_subscription"
        ),
    )
    op.create_index("ix_billing_usage_tenant_id", "billing_usage_record", ["tenant_id"])
    op.create_index("ix_billing_usage_subscription_id", "billing_usage_record", ["subscription_id"])
    op.create_index("ix_billing_usage_metric", "billing_usage_record", ["metric"])
    op.create_index("ix_billing_usage_recorded_at", "billing_usage_record", ["recorded_at"])

    op.execute("ALTER TABLE billing_usage_record ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE billing_usage_record FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY billing_usage_select ON billing_usage_record FOR SELECT "
        f"USING (tenant_id = {TENANT_CTX})"
    )
    op.execute(
        f"CREATE POLICY billing_usage_write ON billing_usage_record FOR ALL "
        f"USING (tenant_id = {TENANT_CTX}) "
        f"WITH CHECK (tenant_id = {TENANT_CTX})"
    )

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON billing_usage_record TO trust_app")


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS billing_usage_write ON billing_usage_record")
    op.execute("DROP POLICY IF EXISTS billing_usage_select ON billing_usage_record")
    op.execute("ALTER TABLE billing_usage_record DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_billing_usage_recorded_at", table_name="billing_usage_record")
    op.drop_index("ix_billing_usage_metric", table_name="billing_usage_record")
    op.drop_index("ix_billing_usage_subscription_id", table_name="billing_usage_record")
    op.drop_index("ix_billing_usage_tenant_id", table_name="billing_usage_record")
    op.drop_table("billing_usage_record")

    op.execute("DROP POLICY IF EXISTS billing_invoice_write ON billing_invoice")
    op.execute("DROP POLICY IF EXISTS billing_invoice_select ON billing_invoice")
    op.execute("ALTER TABLE billing_invoice DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_billing_invoice_invoice_number", table_name="billing_invoice")
    op.drop_index("ix_billing_invoice_status", table_name="billing_invoice")
    op.drop_index("ix_billing_invoice_subscription_id", table_name="billing_invoice")
    op.drop_index("ix_billing_invoice_tenant_id", table_name="billing_invoice")
    op.drop_table("billing_invoice")

    op.execute("DROP POLICY IF EXISTS customer_subscription_write ON customer_subscription")
    op.execute("DROP POLICY IF EXISTS customer_subscription_select ON customer_subscription")
    op.execute("ALTER TABLE customer_subscription DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_customer_subscription_plan_id", table_name="customer_subscription")
    op.drop_index("ix_customer_subscription_status", table_name="customer_subscription")
    op.drop_index("ix_customer_subscription_customer_id", table_name="customer_subscription")
    op.drop_index("ix_customer_subscription_tenant_id", table_name="customer_subscription")
    op.drop_table("customer_subscription")

    op.execute("DROP POLICY IF EXISTS billing_plan_write ON billing_plan")
    op.execute("DROP POLICY IF EXISTS billing_plan_select ON billing_plan")
    op.execute("ALTER TABLE billing_plan DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_billing_plan_is_active", table_name="billing_plan")
    op.drop_index("ix_billing_plan_plan_key", table_name="billing_plan")
    op.drop_index("ix_billing_plan_tenant_id", table_name="billing_plan")
    op.drop_table("billing_plan")
