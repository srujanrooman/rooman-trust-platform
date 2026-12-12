"""forms slice 2: reports, conversion view events, vault sensitive fields, retention purge tracking

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-13
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

APP_ROLE = "trust_app"
TENANT_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
NEW_TABLES = ("form_report", "form_view_event")


def _pk() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "id", pg.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")
    )


def _tenant() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column("tenant_id", pg.UUID(as_uuid=True), sa.ForeignKey("tenant.id"), nullable=False)


def _ts(name: str, **kw):  # type: ignore[no-untyped-def]
    return sa.Column(name, sa.DateTime(timezone=True), **kw)


def upgrade() -> None:
    op.add_column(
        "form_submission",
        sa.Column(
            "encrypted_fields", pg.JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
    )
    op.add_column("form_submission", _ts("retention_purged_at", nullable=True))

    op.create_table(
        "form_report",
        _pk(),
        _tenant(),
        sa.Column(
            "form_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("form.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("report_type", sa.String(32), nullable=False, server_default="list"),
        sa.Column("filters", pg.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("group_by", sa.String(80), nullable=True),
        sa.Column("schedule_cron", sa.String(64), nullable=True),
        sa.Column("recipients", pg.JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        _ts("last_run_at", nullable=True),
        sa.Column("created_by", pg.UUID(as_uuid=True), nullable=False),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "report_type in ('list','kanban','summary')",
            name="ck_form_report_type",
        ),
    )

    op.create_table(
        "form_view_event",
        _pk(),
        _tenant(),
        sa.Column(
            "form_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("form.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("event_type", sa.String(24), nullable=False, server_default="view"),
        sa.Column("source", sa.String(64), nullable=True),
        sa.Column("utm_source", sa.String(120), nullable=True),
        sa.Column("utm_campaign", sa.String(120), nullable=True),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "event_type in ('view','start','submit')",
            name="ck_form_view_event_type",
        ),
    )
    op.create_index(
        "ix_form_view_event_form_created", "form_view_event", ["form_id", "created_at"]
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
    op.drop_column("form_submission", "retention_purged_at")
    op.drop_column("form_submission", "encrypted_fields")
