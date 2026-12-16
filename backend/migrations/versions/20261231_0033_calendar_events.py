"""Standalone calendar events table with RLS.

Revision ID: 0033
Revises: 0032
Create Date: 2026-12-31
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None

TENANT_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    op.create_table(
        "calendar_event",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("owner_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("event_type", sa.String(40), nullable=False, server_default="reminder"),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("all_day", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("recurrence_rule", sa.String(32), nullable=False, server_default="none"),
        sa.Column("reminder_minutes_before", sa.Integer(), nullable=True),
        sa.Column("source_module", sa.String(50), nullable=True),
        sa.Column("source_id", sa.String(100), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="scheduled"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_calendar_event_tenant"),
        sa.ForeignKeyConstraint(["owner_id"], ["app_user.id"], name="fk_calendar_event_owner"),
    )
    op.create_index("ix_calendar_event_tenant_id", "calendar_event", ["tenant_id"])
    op.create_index("ix_calendar_event_start_at", "calendar_event", ["start_at"])
    op.create_index("ix_calendar_event_status", "calendar_event", ["status"])
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON calendar_event TO trust_app")
    op.execute("ALTER TABLE calendar_event ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE calendar_event FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY calendar_event_tenant_isolation ON calendar_event "
        f"USING (tenant_id = {TENANT_CTX}) WITH CHECK (tenant_id = {TENANT_CTX})"
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS calendar_event_tenant_isolation ON calendar_event")
    op.drop_table("calendar_event")
