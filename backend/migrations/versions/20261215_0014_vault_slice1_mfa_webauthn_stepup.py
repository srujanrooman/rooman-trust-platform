"""vault slice 1: TOTP MFA, WebAuthn credentials, recovery codes, and step-up auth

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-15
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

APP_ROLE = "trust_app"
NEW_TABLES = (
    "user_mfa_totp",
    "user_mfa_recovery_code",
    "user_webauthn_credential",
    "auth_challenge",
)


def _pk() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "id", pg.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")
    )


def _ts(name: str, **kw):  # type: ignore[no-untyped-def]
    return sa.Column(name, sa.DateTime(timezone=True), **kw)


def upgrade() -> None:
    op.add_column("auth_session", _ts("step_up_verified_at", nullable=True))

    op.create_table(
        "user_mfa_totp",
        _pk(),
        sa.Column(
            "user_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("app_user.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("secret_nonce", sa.LargeBinary, nullable=False),
        sa.Column("secret_ciphertext", sa.LargeBinary, nullable=False),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("verified", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("last_used_step", sa.BigInteger, nullable=True),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
        _ts("verified_at", nullable=True),
        sa.UniqueConstraint("user_id", name="uq_user_mfa_totp_user"),
    )

    op.create_table(
        "user_mfa_recovery_code",
        _pk(),
        sa.Column(
            "user_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("app_user.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("code_hash", sa.String(255), nullable=False),
        _ts("used_at", nullable=True),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_user_mfa_recovery_user", "user_mfa_recovery_code", ["user_id"])

    op.create_table(
        "user_webauthn_credential",
        _pk(),
        sa.Column(
            "user_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("app_user.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("credential_id", sa.String(512), nullable=False),
        sa.Column("public_key_pem", sa.Text, nullable=False),
        sa.Column("alg", sa.String(16), nullable=False, server_default="ES256"),
        sa.Column("sign_count", sa.BigInteger, nullable=False, server_default="0"),
        sa.Column("transports", pg.JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("label", sa.String(120), nullable=False, server_default="Security Key"),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
        _ts("last_used_at", nullable=True),
        sa.UniqueConstraint("credential_id", name="uq_user_webauthn_cred_id"),
    )
    op.create_index("ix_user_webauthn_user", "user_webauthn_credential", ["user_id"])

    op.create_table(
        "auth_challenge",
        _pk(),
        sa.Column(
            "user_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("app_user.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("challenge", sa.String(255), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("rp_id", sa.String(255), nullable=False),
        sa.Column("origin", sa.String(255), nullable=False),
        _ts("expires_at", nullable=False),
        _ts("used_at", nullable=True),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("challenge", name="uq_auth_challenge_val"),
    )

    for tbl in NEW_TABLES:
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {tbl} TO {APP_ROLE}")


def downgrade() -> None:
    for tbl in reversed(NEW_TABLES):
        op.drop_table(tbl)
    op.drop_column("auth_session", "step_up_verified_at")
