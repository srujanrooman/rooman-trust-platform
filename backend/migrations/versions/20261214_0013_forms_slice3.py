"""forms slice 3: payments, platform integrations, quizzes, timers, and portal admin

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-14
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

APP_ROLE = "trust_app"
TENANT_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
NEW_TABLES = (
    "form_payment_order",
    "form_payment_event",
    "platform_api_key",
    "platform_integration_webhook",
    "platform_webhook_delivery",
    "form_quiz_attempt",
    "form_portal_config",
)


def _pk() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "id", pg.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")
    )


def _tenant() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column("tenant_id", pg.UUID(as_uuid=True), sa.ForeignKey("tenant.id"), nullable=False)


def _ts(name: str, **kw):  # type: ignore[no-untyped-def]
    return sa.Column(name, sa.DateTime(timezone=True), **kw)


def upgrade() -> None:
    op.add_column("form_submission", _ts("started_at", nullable=True))
    op.add_column("form_submission", _ts("expires_at", nullable=True))
    op.add_column(
        "form_submission",
        sa.Column("client_submission_id", sa.String(128), nullable=True),
    )
    op.create_unique_constraint(
        "uq_form_submission_client_id",
        "form_submission",
        ["tenant_id", "form_id", "client_submission_id"],
    )

    op.create_table(
        "form_payment_order",
        _pk(),
        _tenant(),
        sa.Column(
            "form_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("form.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "submission_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("form_submission.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("order_number", sa.String(64), nullable=False),
        sa.Column("provider", sa.String(40), nullable=False, server_default="mock_local"),
        sa.Column("provider_order_id", sa.String(128), nullable=True),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False, server_default="INR"),
        sa.Column("amount_minor", sa.BigInteger, nullable=False),
        sa.Column("line_items", pg.JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("status", sa.String(24), nullable=False, server_default="created"),
        sa.Column("receipt_number", sa.String(64), nullable=True),
        sa.Column("receipt_data", pg.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        _ts("paid_at", nullable=True),
        sa.Column("created_by", pg.UUID(as_uuid=True), nullable=True),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
        _ts("updated_at", nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_form_payment_order_idem"),
        sa.CheckConstraint(
            "status in ('created','pending','authorized','paid','failed','refunded','cancelled')",
            name="ck_form_payment_order_status",
        ),
        sa.CheckConstraint("amount_minor >= 0", name="ck_form_payment_order_amount"),
    )
    op.create_index("ix_form_payment_order_form", "form_payment_order", ["form_id", "created_at"])

    op.create_table(
        "form_payment_event",
        _pk(),
        _tenant(),
        sa.Column(
            "order_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("form_payment_order.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("event_type", sa.String(40), nullable=False),
        sa.Column("provider_event_id", sa.String(128), nullable=True),
        sa.Column("payload", pg.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("verified", sa.Boolean, nullable=False, server_default=sa.text("false")),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "provider_event_id", name="uq_form_payment_event_pid"),
    )

    op.create_table(
        "platform_api_key",
        _pk(),
        _tenant(),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("key_prefix", sa.String(16), nullable=False),
        sa.Column("key_hash", sa.String(64), nullable=False),
        sa.Column("scopes", pg.JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        _ts("expires_at", nullable=True),
        _ts("last_used_at", nullable=True),
        sa.Column("created_by", pg.UUID(as_uuid=True), nullable=False),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
        _ts("revoked_at", nullable=True),
        sa.UniqueConstraint("key_hash", name="uq_platform_api_key_hash"),
    )
    op.create_index("ix_platform_api_key_tenant", "platform_api_key", ["tenant_id", "active"])

    op.create_table(
        "platform_integration_webhook",
        _pk(),
        _tenant(),
        sa.Column("product", sa.String(40), nullable=False, server_default="forms"),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("url", sa.String(512), nullable=False),
        sa.Column("secret_hmac", sa.String(128), nullable=False),
        sa.Column("events", pg.JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("field_mapping", pg.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("created_by", pg.UUID(as_uuid=True), nullable=False),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "platform_webhook_delivery",
        _pk(),
        _tenant(),
        sa.Column(
            "webhook_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("platform_integration_webhook.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("event_id", sa.String(64), nullable=False),
        sa.Column("event_type", sa.String(80), nullable=False),
        sa.Column("payload", pg.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("signature", sa.String(128), nullable=False),
        sa.Column("timestamp_epoch", sa.BigInteger, nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("last_status_code", sa.Integer, nullable=True),
        sa.Column("last_error", sa.String(500), nullable=True),
        _ts("next_retry_at", nullable=True),
        _ts("delivered_at", nullable=True),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("webhook_id", "event_id", name="uq_platform_webhook_delivery_event"),
    )

    op.create_table(
        "form_quiz_attempt",
        _pk(),
        _tenant(),
        sa.Column(
            "form_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("form.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "form_version_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("form_version.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "submission_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("form_submission.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("respondent_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("respondent_email", sa.String(320), nullable=True),
        sa.Column("attempt_no", sa.Integer, nullable=False, server_default="1"),
        sa.Column("score", sa.Numeric(10, 2), nullable=False, server_default="0"),
        sa.Column("max_score", sa.Numeric(10, 2), nullable=False, server_default="0"),
        sa.Column("percentage", sa.Numeric(5, 2), nullable=False, server_default="0"),
        sa.Column("passed", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column(
            "grading_breakdown", pg.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        _ts("started_at", nullable=True),
        _ts("submitted_at", nullable=False, server_default=sa.func.now()),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_form_quiz_attempt_form", "form_quiz_attempt", ["form_id", "created_at"])

    op.create_table(
        "form_portal_config",
        _pk(),
        _tenant(),
        sa.Column("portal_slug", sa.String(80), nullable=False),
        sa.Column("brand_name", sa.String(160), nullable=False),
        sa.Column("logo_url", sa.String(512), nullable=True),
        sa.Column("primary_color", sa.String(16), nullable=False, server_default="#2D7A3E"),
        sa.Column("accent_color", sa.String(16), nullable=False, server_default="#1E3A5F"),
        sa.Column("custom_domain", sa.String(255), nullable=True),
        sa.Column("verification_token", sa.String(128), nullable=False),
        sa.Column("dns_verified", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column(
            "tls_status", sa.String(32), nullable=False, server_default="not_configured"
        ),
        _ts("verified_at", nullable=True),
        sa.Column("published", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("updated_by", pg.UUID(as_uuid=True), nullable=False),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
        _ts("updated_at", nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", name="uq_form_portal_config_tenant"),
        sa.UniqueConstraint("portal_slug", name="uq_form_portal_config_slug"),
        sa.CheckConstraint(
            "tls_status in ('not_configured','pending_dns','dns_verified_tls_pending','active')",
            name="ck_form_portal_tls_status",
        ),
    )

    for tbl in NEW_TABLES:
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {tbl} TO {APP_ROLE}")
        op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {tbl} TO {APP_ROLE} "
            f"USING (tenant_id = {TENANT_CTX}) WITH CHECK (tenant_id = {TENANT_CTX})"
        )


def downgrade() -> None:
    for tbl in reversed(NEW_TABLES):
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {tbl}")
        op.drop_table(tbl)
    op.drop_constraint("uq_form_submission_client_id", "form_submission", type_="unique")
    op.drop_column("form_submission", "client_submission_id")
    op.drop_column("form_submission", "expires_at")
    op.drop_column("form_submission", "started_at")
