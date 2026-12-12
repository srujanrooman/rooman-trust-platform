"""rooman sign: reusable internal simple electronic signature service tables with RLS & hash-chained audit

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-11
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

APP_ROLE = "trust_app"
TENANT_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
SIGN_TABLES = (
    "sign_envelope",
    "sign_signer",
    "sign_field",
    "sign_audit_event",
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
    op.create_table(
        "sign_envelope",
        _pk(),
        _tenant(),
        sa.Column("source_module", sa.String(64), nullable=False, server_default="contracts"),
        sa.Column("source_entity_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("signing_order", sa.String(24), nullable=False, server_default="parallel"),
        sa.Column(
            "signature_assurance_level",
            sa.String(64),
            nullable=False,
            server_default="simple_electronic_signature",
        ),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("document_sha256", sa.String(64), nullable=False),
        sa.Column("source_storage_key", sa.String(512), nullable=True),
        sa.Column("signed_storage_key", sa.String(512), nullable=True),
        sa.Column("signed_document_sha256", sa.String(64), nullable=True),
        sa.Column("evidence_storage_key", sa.String(512), nullable=True),
        _ts("expires_at", nullable=True),
        _ts("completed_at", nullable=True),
        _ts("cancelled_at", nullable=True),
        sa.Column("created_by", pg.UUID(as_uuid=True), nullable=True),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
        _ts("updated_at", nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("id", "tenant_id", name="uq_sign_envelope_id_tenant"),
        sa.CheckConstraint(
            "signing_order in ('parallel','sequential')",
            name="ck_sign_envelope_order",
        ),
        sa.CheckConstraint(
            "status in ('pending','in_progress','completed','expired','cancelled')",
            name="ck_sign_envelope_status",
        ),
    )
    op.create_index(
        "ix_sign_envelope_tenant_source",
        "sign_envelope",
        ["tenant_id", "source_module", "source_entity_id"],
    )

    op.create_table(
        "sign_signer",
        _pk(),
        _tenant(),
        sa.Column("envelope_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("role", sa.String(64), nullable=False, server_default="signer"),
        sa.Column("routing_order", sa.Integer, nullable=False, server_default="1"),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("access_token_hash", sa.String(64), nullable=False),
        sa.Column("otp_hash", sa.String(64), nullable=True),
        _ts("otp_expires_at", nullable=True),
        _ts("otp_verified_at", nullable=True),
        sa.Column("otp_attempts", sa.Integer, nullable=False, server_default="0"),
        _ts("consent_accepted_at", nullable=True),
        sa.Column("signature_type", sa.String(24), nullable=True),
        sa.Column("signature_value", sa.Text, nullable=True),
        sa.Column("signer_ip", sa.String(64), nullable=True),
        sa.Column("signer_user_agent", sa.String(512), nullable=True),
        _ts("signed_at", nullable=True),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["envelope_id", "tenant_id"],
            ["sign_envelope.id", "sign_envelope.tenant_id"],
            name="fk_sign_signer_envelope_tenant",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "status in ('pending','sent','verified','signed','declined','expired')",
            name="ck_sign_signer_status",
        ),
    )
    op.create_index("ix_sign_signer_token_hash", "sign_signer", ["access_token_hash"])
    op.create_index("ix_sign_signer_envelope", "sign_signer", ["envelope_id", "routing_order"])

    op.create_table(
        "sign_field",
        _pk(),
        _tenant(),
        sa.Column("envelope_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "signer_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("sign_signer.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("field_type", sa.String(32), nullable=False, server_default="signature"),
        sa.Column("label", sa.String(120), nullable=False, server_default="Signature"),
        sa.Column("page_no", sa.Integer, nullable=False, server_default="1"),
        sa.Column("x", sa.Float, nullable=False, server_default="0.1"),
        sa.Column("y", sa.Float, nullable=False, server_default="0.75"),
        sa.Column("width", sa.Float, nullable=False, server_default="0.3"),
        sa.Column("height", sa.Float, nullable=False, server_default="0.08"),
        sa.Column("required", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("value", sa.Text, nullable=True),
        _ts("filled_at", nullable=True),
        sa.ForeignKeyConstraint(
            ["envelope_id", "tenant_id"],
            ["sign_envelope.id", "sign_envelope.tenant_id"],
            name="fk_sign_field_envelope_tenant",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "field_type in ('signature','initials','date','text')",
            name="ck_sign_field_type",
        ),
    )

    op.create_table(
        "sign_audit_event",
        _pk(),
        _tenant(),
        sa.Column("envelope_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("seq_no", sa.Integer, nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("actor_email", sa.String(320), nullable=True),
        sa.Column("actor_ip", sa.String(64), nullable=True),
        sa.Column("payload", pg.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("prev_hash", sa.String(64), nullable=False),
        sa.Column("event_hash", sa.String(64), nullable=False),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["envelope_id", "tenant_id"],
            ["sign_envelope.id", "sign_envelope.tenant_id"],
            name="fk_sign_audit_envelope_tenant",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("envelope_id", "seq_no", name="uq_sign_audit_seq"),
    )

    for tbl in SIGN_TABLES:
        if tbl == "sign_audit_event":
            op.execute(f"GRANT SELECT, INSERT ON {tbl} TO {APP_ROLE}")
        else:
            op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {tbl} TO {APP_ROLE}")
        op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {tbl} TO {APP_ROLE} "
            f"USING (tenant_id = {TENANT_CTX}) WITH CHECK (tenant_id = {TENANT_CTX})"
        )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_sign_audit_mutation()
        RETURNS TRIGGER AS $$
        BEGIN
            RAISE EXCEPTION 'sign_audit_event is append-only; UPDATE and DELETE are prohibited';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_sign_audit_append_only
        BEFORE UPDATE OR DELETE ON sign_audit_event
        FOR EACH ROW EXECUTE FUNCTION prevent_sign_audit_mutation();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_sign_audit_append_only ON sign_audit_event")
    op.execute("DROP FUNCTION IF EXISTS prevent_sign_audit_mutation()")
    for tbl in reversed(SIGN_TABLES):
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {tbl}")
        op.drop_table(tbl)
