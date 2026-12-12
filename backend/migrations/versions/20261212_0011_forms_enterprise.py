"""forms enterprise: public links, embed, approvals, comments, webhooks, notifications

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-12
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

APP_ROLE = "trust_app"
TENANT_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
NEW_TABLES = (
    "form_approval_stage",
    "form_submission_comment",
    "form_webhook",
    "form_webhook_delivery",
    "form_notification_log",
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
    # 1. Extend form
    op.add_column(
        "form",
        sa.Column("public_enabled", sa.Boolean, nullable=False, server_default=sa.text("false")),
    )
    op.add_column("form", sa.Column("public_token_hash", sa.String(64), nullable=True))
    op.add_column("form", sa.Column("public_slug", sa.String(120), nullable=True))
    op.add_column(
        "form",
        sa.Column("embed_enabled", sa.Boolean, nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "form",
        sa.Column(
            "embed_allowed_origins", pg.JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
    )
    op.add_column("form", sa.Column("folder_id", pg.UUID(as_uuid=True), nullable=True))
    op.add_column("form", sa.Column("owner_id", pg.UUID(as_uuid=True), nullable=True))
    op.add_column(
        "form",
        sa.Column("settings", pg.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
    )
    op.create_index("ix_form_public_token_hash", "form", ["public_token_hash"])

    # 2. Extend form_submission (allow anonymous submitter_id=NULL)
    op.alter_column(
        "form_submission", "submitter_id", existing_type=pg.UUID(as_uuid=True), nullable=True
    )
    op.add_column(
        "form_submission",
        sa.Column("is_anonymous", sa.Boolean, nullable=False, server_default=sa.text("false")),
    )
    op.add_column("form_submission", sa.Column("respondent_email", sa.String(320), nullable=True))
    op.add_column("form_submission", sa.Column("assigned_to", pg.UUID(as_uuid=True), nullable=True))
    op.add_column("form_submission", sa.Column("current_stage_no", sa.Integer, nullable=True))
    op.add_column(
        "form_submission",
        sa.Column("metadata", pg.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
    )
    op.alter_column(
        "form_submission_history",
        "actor_id",
        existing_type=pg.UUID(as_uuid=True),
        nullable=True,
    )

    # 3. Multi-level approval stages
    op.create_table(
        "form_approval_stage",
        _pk(),
        _tenant(),
        sa.Column(
            "submission_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("form_submission.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("stage_no", sa.Integer, nullable=False),
        sa.Column("stage_name", sa.String(120), nullable=False),
        sa.Column(
            "required_role", sa.String(80), nullable=False, server_default="compliance_officer"
        ),
        sa.Column("assigned_user_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("delegated_to_user_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("delegated_by_user_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("decided_by", pg.UUID(as_uuid=True), nullable=True),
        _ts("decided_at", nullable=True),
        sa.Column("comment", sa.String(1000), nullable=True),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("submission_id", "stage_no", name="uq_form_approval_stage_sub_no"),
        sa.CheckConstraint(
            "status in ('pending','approved','rejected','returned')",
            name="ck_form_approval_stage_status",
        ),
    )

    # 4. Submission comments
    op.create_table(
        "form_submission_comment",
        _pk(),
        _tenant(),
        sa.Column(
            "submission_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("form_submission.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("author_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("body", sa.String(2000), nullable=False),
        sa.Column("is_internal", sa.Boolean, nullable=False, server_default=sa.text("true")),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
    )

    # 5. Webhooks & deliveries
    op.create_table(
        "form_webhook",
        _pk(),
        _tenant(),
        sa.Column(
            "form_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("form.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("url", sa.String(512), nullable=False),
        sa.Column("secret_hmac", sa.String(128), nullable=False),
        sa.Column(
            "events",
            pg.JSONB,
            nullable=False,
            server_default=sa.text("'[\"form.submission.submitted\"]'::jsonb"),
        ),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("created_by", pg.UUID(as_uuid=True), nullable=False),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "form_webhook_delivery",
        _pk(),
        _tenant(),
        sa.Column(
            "webhook_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("form_webhook.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("submission_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("event_type", sa.String(80), nullable=False),
        sa.Column("payload", pg.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("last_status_code", sa.Integer, nullable=True),
        sa.Column("last_error", sa.String(500), nullable=True),
        _ts("next_retry_at", nullable=True),
        _ts("delivered_at", nullable=True),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "status in ('pending','delivered','failed')",
            name="ck_form_webhook_delivery_status",
        ),
    )

    # 6. Notification delivery log
    op.create_table(
        "form_notification_log",
        _pk(),
        _tenant(),
        sa.Column("form_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("submission_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("recipient", sa.String(320), nullable=False),
        sa.Column("channel", sa.String(32), nullable=False, server_default="email"),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="sent"),
        sa.Column("error", sa.String(500), nullable=True),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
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

    op.alter_column(
        "form_submission_history",
        "actor_id",
        existing_type=pg.UUID(as_uuid=True),
        nullable=False,
    )
    for col in ("metadata", "current_stage_no", "assigned_to", "respondent_email", "is_anonymous"):
        op.drop_column("form_submission", col)
    op.alter_column(
        "form_submission", "submitter_id", existing_type=pg.UUID(as_uuid=True), nullable=False
    )

    op.drop_index("ix_form_public_token_hash", table_name="form")
    for col in (
        "settings",
        "owner_id",
        "folder_id",
        "embed_allowed_origins",
        "embed_enabled",
        "public_slug",
        "public_token_hash",
        "public_enabled",
    ):
        op.drop_column("form", col)
