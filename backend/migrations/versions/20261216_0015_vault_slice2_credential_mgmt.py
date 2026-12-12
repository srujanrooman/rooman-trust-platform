"""vault slice 2: password policies, credential history, breach/reuse/health metadata, and rotation jobs

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-16
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

APP_ROLE = "trust_app"
TENANT_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
NEW_TABLES = (
    "vault_password_policy",
    "vault_item_version",
    "vault_rotation_job",
)


def _pk() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "id", pg.UUID(as_uuid=True), primary_key=True, server_default=text_gen_uuid()
    )


def text_gen_uuid():  # type: ignore[no-untyped-def]
    return sa.text("gen_random_uuid()")


def _tenant() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column("tenant_id", pg.UUID(as_uuid=True), sa.ForeignKey("tenant.id"), nullable=False)


def _ts(name: str, **kw):  # type: ignore[no-untyped-def]
    return sa.Column(name, sa.DateTime(timezone=True), **kw)


def upgrade() -> None:
    op.create_table(
        "vault_password_policy",
        _pk(),
        _tenant(),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("is_default", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("min_length", sa.SmallInteger, nullable=False, server_default="12"),
        sa.Column("max_length", sa.SmallInteger, nullable=False, server_default="128"),
        sa.Column("require_upper", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("require_lower", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("require_digit", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("require_symbol", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("max_age_days", sa.Integer, nullable=True),
        sa.Column("forbid_reuse", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("check_breach", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("created_by", pg.UUID(as_uuid=True), nullable=False),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
        _ts("updated_at", nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "name", name="uq_vault_policy_tenant_name"),
    )

    op.add_column("vault_item", sa.Column("secret_hmac", sa.String(64), nullable=True))
    op.add_column(
        "vault_item", sa.Column("strength_score", sa.SmallInteger, nullable=False, server_default="0")
    )
    op.add_column(
        "vault_item",
        sa.Column("is_weak", sa.Boolean, nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "vault_item",
        sa.Column("is_breached", sa.Boolean, nullable=False, server_default=sa.text("false")),
    )
    op.add_column("vault_item", _ts("breach_checked_at", nullable=True))
    op.add_column(
        "vault_item",
        sa.Column(
            "policy_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("vault_password_policy.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column("vault_item", sa.Column("rotation_adapter", sa.String(40), nullable=True))
    op.add_column("vault_item", sa.Column("rotation_target_ref", sa.String(255), nullable=True))
    op.add_column("vault_item", _ts("last_reminder_sent_at", nullable=True))

    op.create_table(
        "vault_item_version",
        _pk(),
        _tenant(),
        sa.Column(
            "item_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("vault_item.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version_no", sa.Integer, nullable=False),
        sa.Column("enc_version", sa.SmallInteger, nullable=False, server_default="1"),
        sa.Column("nonce", sa.LargeBinary, nullable=False),
        sa.Column("ciphertext", sa.LargeBinary, nullable=False),
        sa.Column("wrapped_dek", sa.LargeBinary, nullable=False),
        sa.Column("key_ref", sa.String(120), nullable=False),
        sa.Column("strength_score", sa.SmallInteger, nullable=False, server_default="0"),
        sa.Column("created_by", pg.UUID(as_uuid=True), nullable=False),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("item_id", "version_no", name="uq_vault_item_version_no"),
    )

    op.create_table(
        "vault_rotation_job",
        _pk(),
        _tenant(),
        sa.Column(
            "item_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("vault_item.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("adapter", sa.String(40), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("error_message", sa.String(500), nullable=True),
        sa.Column("triggered_by", pg.UUID(as_uuid=True), nullable=False),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
        _ts("completed_at", nullable=True),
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
    for tbl in reversed(NEW_TABLES[1:]):
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {tbl}")
        op.drop_table(tbl)
    for col in (
        "last_reminder_sent_at",
        "rotation_target_ref",
        "rotation_adapter",
        "policy_id",
        "breach_checked_at",
        "is_breached",
        "is_weak",
        "strength_score",
        "secret_hmac",
    ):
        op.drop_column("vault_item", col)
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON vault_password_policy")
    op.drop_table("vault_password_policy")
