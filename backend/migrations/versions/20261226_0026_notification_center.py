"""Notification Center tables.

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-26
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None

TENANT_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    op.create_table(
        "notification",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("kind", sa.String(40), nullable=False, server_default="info"),
        sa.Column("status", sa.String(24), nullable=False, server_default="unread"),
        sa.Column("action_url", sa.String(512), nullable=True),
        sa.Column("action_label", sa.String(100), nullable=True),
        sa.Column("source_module", sa.String(40), nullable=True),
        sa.Column("source_event_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("read_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.UniqueConstraint("tenant_id", "id", name="uq_notification_tenant_id"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["membership.tenant_id", "membership.user_id"],
            name="fk_notification_membership",
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_notification_tenant"),
        sa.ForeignKeyConstraint(["user_id"], ["app_user.id"], name="fk_notification_user"),
        sa.ForeignKeyConstraint(["read_by"], ["app_user.id"], name="fk_notification_read_by"),
    )
    op.create_index("ix_notification_tenant_id", "notification", ["tenant_id"])
    op.create_index("ix_notification_user_id", "notification", ["user_id"])
    op.create_index("ix_notification_status", "notification", ["status"])
    op.create_index("ix_notification_created_at", "notification", ["created_at"])

    op.execute("ALTER TABLE notification ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE notification FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY notification_select ON notification FOR SELECT "
        f"USING (tenant_id = {TENANT_CTX} AND user_id = NULLIF(current_setting('app.user_id', true), '')::uuid)"
    )
    op.execute(
        f"CREATE POLICY notification_insert ON notification FOR INSERT WITH CHECK (tenant_id = {TENANT_CTX})"
    )
    op.execute(
        f"CREATE POLICY notification_update ON notification FOR UPDATE "
        f"USING (tenant_id = {TENANT_CTX} AND user_id = NULLIF(current_setting('app.user_id', true), '')::uuid) "
        f"WITH CHECK (tenant_id = {TENANT_CTX} AND user_id = NULLIF(current_setting('app.user_id', true), '')::uuid)"
    )
    op.execute(
        f"CREATE POLICY notification_delete ON notification FOR DELETE "
        f"USING (tenant_id = {TENANT_CTX} AND user_id = NULLIF(current_setting('app.user_id', true), '')::uuid)"
    )

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON notification TO trust_app")

    op.create_table(
        "notification_preference",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("email_enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("in_app_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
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
            ["tenant_id", "user_id"],
            ["membership.tenant_id", "membership.user_id"],
            name="fk_notification_pref_membership",
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_notification_pref_tenant"),
        sa.ForeignKeyConstraint(["user_id"], ["app_user.id"], name="fk_notification_pref_user"),
        sa.UniqueConstraint("user_id", "kind", name="uq_notification_pref_user_kind"),
    )
    op.create_index("ix_notification_pref_tenant_id", "notification_preference", ["tenant_id"])
    op.create_index("ix_notification_pref_user_id", "notification_preference", ["user_id"])

    op.execute("ALTER TABLE notification_preference ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE notification_preference FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY notification_preference_select ON notification_preference FOR SELECT "
        f"USING (tenant_id = {TENANT_CTX} AND user_id = NULLIF(current_setting('app.user_id', true), '')::uuid)"
    )
    op.execute(
        f"CREATE POLICY notification_preference_write ON notification_preference FOR ALL "
        f"USING (tenant_id = {TENANT_CTX} AND user_id = NULLIF(current_setting('app.user_id', true), '')::uuid) "
        f"WITH CHECK (tenant_id = {TENANT_CTX} AND user_id = NULLIF(current_setting('app.user_id', true), '')::uuid)"
    )

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON notification_preference TO trust_app")

    op.create_table(
        "notification_delivery",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("notification_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("channel", sa.String(20), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("recipient", sa.String(320), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.String(500), nullable=True),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "notification_id"],
            ["notification.tenant_id", "notification.id"],
            name="fk_notification_delivery_notification",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_notification_delivery_tenant_id", "notification_delivery", ["tenant_id"])
    op.create_index(
        "ix_notification_delivery_notification_id", "notification_delivery", ["notification_id"]
    )
    op.create_index("ix_notification_delivery_status", "notification_delivery", ["status"])

    op.execute("ALTER TABLE notification_delivery ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE notification_delivery FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY notification_delivery_select ON notification_delivery FOR SELECT "  # noqa: S608
        f"USING (tenant_id = {TENANT_CTX} AND EXISTS "
        "(SELECT 1 FROM notification n WHERE n.id = notification_id AND n.tenant_id = notification_delivery.tenant_id "
        "AND n.user_id = NULLIF(current_setting('app.user_id', true), '')::uuid))"
    )

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON notification_delivery TO trust_app")


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS notification_delivery_select ON notification_delivery")
    op.execute("ALTER TABLE notification_delivery DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_notification_delivery_status", table_name="notification_delivery")
    op.drop_index("ix_notification_delivery_notification_id", table_name="notification_delivery")
    op.drop_index("ix_notification_delivery_tenant_id", table_name="notification_delivery")
    op.drop_table("notification_delivery")

    op.execute("DROP POLICY IF EXISTS notification_preference_write ON notification_preference")
    op.execute("DROP POLICY IF EXISTS notification_preference_select ON notification_preference")
    op.execute("ALTER TABLE notification_preference DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_notification_pref_user_id", table_name="notification_preference")
    op.drop_index("ix_notification_pref_tenant_id", table_name="notification_preference")
    op.drop_table("notification_preference")

    op.execute("DROP POLICY IF EXISTS notification_insert ON notification")
    op.execute("DROP POLICY IF EXISTS notification_update ON notification")
    op.execute("DROP POLICY IF EXISTS notification_delete ON notification")
    op.execute("DROP POLICY IF EXISTS notification_select ON notification")
    op.execute("ALTER TABLE notification DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_notification_created_at", table_name="notification")
    op.drop_index("ix_notification_status", table_name="notification")
    op.drop_index("ix_notification_user_id", table_name="notification")
    op.drop_index("ix_notification_tenant_id", table_name="notification")
    op.drop_table("notification")
