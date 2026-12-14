"""contracts enterprise: authoring, redlines, external sharing, parallel/delegated approvals, notifications

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-10
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

APP_ROLE = "trust_app"
TENANT_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
NEW_TABLES = (
    "contract_redline",
    "contract_share_link",
    "contract_collaborator",
    "contract_notification",
    "contract_notification_preference",
)


def _pk() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "id", pg.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")
    )


def _tenant() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column("tenant_id", pg.UUID(as_uuid=True), sa.ForeignKey("tenant.id"), nullable=False)


def _ts(name: str, **kw):  # type: ignore[no-untyped-def]
    return sa.Column(name, sa.DateTime(timezone=True), **kw)


def _contract_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["contract_id", "tenant_id"],
        ["contract.id", "contract.tenant_id"],
        name=f"fk_{table}_contract_tenant",
    )


def upgrade() -> None:
    # 1. Backward-compatible extensions to existing contracts tables
    op.add_column(
        "contract_template",
        sa.Column("is_system", sa.Boolean, nullable=False, server_default=sa.text("false")),
    )
    op.add_column("contract_template", sa.Column("variables_schema", pg.JSONB, nullable=True))

    op.add_column("contract", sa.Column("custom_fields", pg.JSONB, nullable=True))
    op.add_column(
        "contract",
        sa.Column("auto_renew", sa.Boolean, nullable=False, server_default=sa.text("false")),
    )
    op.add_column("contract", sa.Column("auto_renew_term_days", sa.Integer, nullable=True))
    op.add_column("contract", sa.Column("extension_days", sa.Integer, nullable=True))
    op.add_column("contract", sa.Column("estimated_value_delta", sa.Numeric(14, 2), nullable=True))
    op.add_column("contract", sa.Column("actual_value_delta", sa.Numeric(14, 2), nullable=True))
    op.add_column("contract", _ts("archived_at", nullable=True))

    op.drop_constraint("ck_contract_relationship_kind", "contract", type_="check")
    op.create_check_constraint(
        "ck_contract_relationship_kind",
        "contract",
        "relationship_kind in ('original','amendment','renewal','extension')",
    )

    op.add_column("contract_version", sa.Column("rich_html", sa.Text, nullable=True))
    op.add_column(
        "contract_version",
        sa.Column("restored_from_version_id", pg.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "contract_version",
        sa.Column("is_autosave", sa.Boolean, nullable=False, server_default=sa.text("false")),
    )

    op.add_column(
        "contract_comment",
        sa.Column("parent_comment_id", pg.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "contract_comment",
        sa.Column("is_external", sa.Boolean, nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "contract_comment",
        sa.Column("external_author_label", sa.String(200), nullable=True),
    )

    op.add_column(
        "contract_approval",
        sa.Column("approval_mode", sa.String(20), nullable=False, server_default="sequential"),
    )
    op.add_column(
        "contract_approval",
        sa.Column("delegated_to_user_id", pg.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "contract_approval",
        sa.Column("delegated_by_user_id", pg.UUID(as_uuid=True), nullable=True),
    )
    op.add_column("contract_approval", _ts("delegated_at", nullable=True))
    op.add_column("contract_approval", _ts("reminder_sent_at", nullable=True))
    op.create_check_constraint(
        "ck_contract_approval_mode",
        "contract_approval",
        "approval_mode in ('sequential','parallel')",
    )

    op.add_column(
        "signature_request",
        sa.Column("signing_order", sa.String(20), nullable=False, server_default="parallel"),
    )
    op.add_column(
        "signature_request",
        sa.Column("signed_document_key", sa.String(200), nullable=True),
    )
    op.create_check_constraint(
        "ck_signature_signing_order",
        "signature_request",
        "signing_order in ('sequential','parallel')",
    )

    op.add_column(
        "contract_obligation",
        sa.Column("evidence_storage_key", sa.String(200), nullable=True),
    )
    op.add_column(
        "contract_obligation",
        sa.Column("evidence_filename", sa.String(150), nullable=True),
    )
    op.add_column(
        "contract_obligation",
        sa.Column("evidence_sha256", sa.String(64), nullable=True),
    )
    op.add_column(
        "contract_obligation",
        sa.Column("next_occurrence_id", pg.UUID(as_uuid=True), nullable=True),
    )

    # 2. New tenant-scoped tables
    op.create_table(
        "contract_redline",
        _pk(),
        _tenant(),
        sa.Column("contract_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("contract_version_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("author_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("is_external", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("external_author_label", sa.String(200), nullable=True),
        sa.Column("section_label", sa.String(120), nullable=False, server_default="Body"),
        sa.Column("original_text", sa.Text, nullable=False),
        sa.Column("proposed_text", sa.Text, nullable=False),
        sa.Column("rationale", sa.String(1000), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("decided_by", pg.UUID(as_uuid=True), nullable=True),
        _ts("decided_at", nullable=True),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
        _contract_fk("contract_redline"),
        sa.ForeignKeyConstraint(
            ["contract_version_id", "tenant_id"],
            ["contract_version.id", "contract_version.tenant_id"],
            name="fk_contract_redline_version_tenant",
        ),
        sa.CheckConstraint(
            "status in ('pending','accepted','rejected')",
            name="ck_contract_redline_status",
        ),
    )
    op.create_index(
        "ix_contract_redline_contract", "contract_redline", ["tenant_id", "contract_id"]
    )

    op.create_table(
        "contract_share_link",
        _pk(),
        _tenant(),
        sa.Column("contract_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("recipient_email", sa.String(320), nullable=False),
        sa.Column("recipient_name", sa.String(200), nullable=False),
        sa.Column("permission", sa.String(20), nullable=False, server_default="comment"),
        sa.Column("password_hash", sa.String(256), nullable=True),
        _ts("expires_at", nullable=False),
        _ts("revoked_at", nullable=True),
        sa.Column("created_by", pg.UUID(as_uuid=True), nullable=False),
        _ts("last_accessed_at", nullable=True),
        sa.Column("access_count", sa.Integer, nullable=False, server_default="0"),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
        _contract_fk("contract_share_link"),
        sa.UniqueConstraint("token_hash", name="uq_contract_share_token_hash"),
        sa.CheckConstraint(
            "permission in ('view','comment','redline')",
            name="ck_contract_share_permission",
        ),
    )
    op.create_index(
        "ix_contract_share_contract", "contract_share_link", ["tenant_id", "contract_id"]
    )

    op.create_table(
        "contract_collaborator",
        _pk(),
        _tenant(),
        sa.Column("contract_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("role", sa.String(20), nullable=False, server_default="reviewer"),
        sa.Column("assigned_by", pg.UUID(as_uuid=True), nullable=False),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
        _contract_fk("contract_collaborator"),
        sa.UniqueConstraint("tenant_id", "contract_id", "user_id", name="uq_contract_collab_user"),
        sa.CheckConstraint(
            "role in ('owner','editor','reviewer','fill_fields','viewer')",
            name="ck_contract_collab_role",
        ),
    )
    op.create_index(
        "ix_contract_collab_contract", "contract_collaborator", ["tenant_id", "contract_id"]
    )

    op.create_table(
        "contract_notification",
        _pk(),
        _tenant(),
        sa.Column("user_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("contract_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("kind", sa.String(50), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("body", sa.String(2000), nullable=False),
        _ts("read_at", nullable=True),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_contract_notif_idemp"),
    )
    op.create_index(
        "ix_contract_notif_user", "contract_notification", ["tenant_id", "user_id", "created_at"]
    )

    op.create_table(
        "contract_notification_preference",
        _pk(),
        _tenant(),
        sa.Column("user_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("email_enabled", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("in_app_enabled", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("renewal_days_before", sa.Integer, nullable=False, server_default="30"),
        sa.Column("obligation_days_before", sa.Integer, nullable=False, server_default="7"),
        sa.Column("approval_reminders", sa.Boolean, nullable=False, server_default=sa.text("true")),
        _ts("updated_at", nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "user_id", name="uq_contract_notif_pref_user"),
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

    for col in (
        "next_occurrence_id",
        "evidence_sha256",
        "evidence_filename",
        "evidence_storage_key",
    ):
        op.drop_column("contract_obligation", col)

    op.drop_constraint("ck_signature_signing_order", "signature_request", type_="check")
    op.drop_column("signature_request", "signed_document_key")
    op.drop_column("signature_request", "signing_order")

    op.drop_constraint("ck_contract_approval_mode", "contract_approval", type_="check")
    for col in (
        "reminder_sent_at",
        "delegated_at",
        "delegated_by_user_id",
        "delegated_to_user_id",
        "approval_mode",
    ):
        op.drop_column("contract_approval", col)

    for col in ("external_author_label", "is_external", "parent_comment_id"):
        op.drop_column("contract_comment", col)

    for col in ("is_autosave", "restored_from_version_id", "rich_html"):
        op.drop_column("contract_version", col)

    op.drop_constraint("ck_contract_relationship_kind", "contract", type_="check")
    op.create_check_constraint(
        "ck_contract_relationship_kind",
        "contract",
        "relationship_kind in ('original','amendment','renewal')",
    )
    for col in (
        "archived_at",
        "actual_value_delta",
        "estimated_value_delta",
        "extension_days",
        "auto_renew_term_days",
        "auto_renew",
        "custom_fields",
    ):
        op.drop_column("contract", col)

    op.drop_column("contract_template", "variables_schema")
    op.drop_column("contract_template", "is_system")
