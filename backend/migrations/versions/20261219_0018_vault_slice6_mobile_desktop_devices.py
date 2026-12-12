"""Vault Slice 6: tenant-scoped user_device registration and remote revocation.

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-19
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_device",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenant.id"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("app_user.id"),
            nullable=False,
        ),
        sa.Column(
            "session_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("auth_session.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("device_name", sa.String(120), nullable=False),
        sa.Column("platform", sa.String(24), nullable=False),
        sa.Column("device_fingerprint", sa.String(128), nullable=False),
        sa.Column("app_version", sa.String(40), nullable=False, server_default="1.0.0"),
        sa.Column(
            "biometric_enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column(
            "last_active_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "tenant_id", "user_id", "device_fingerprint", name="uq_user_device_fp"
        ),
    )
    op.create_index("ix_user_device_tenant_user", "user_device", ["tenant_id", "user_id"])
    op.execute("ALTER TABLE user_device ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE user_device FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY tenant_isolation ON user_device
        USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
        WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
        """
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON user_device TO trust_app")


def downgrade() -> None:
    op.drop_table("user_device")
