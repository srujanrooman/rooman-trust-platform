"""initial platform schema: tenant, outbox_event, inbox_processed, audit_event + RLS

Revision ID: 0001
Revises:
Create Date: 2026-12-02
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

TENANT_TABLES = ("outbox_event", "inbox_processed", "audit_event")
APP_ROLE = "trust_app"  # created by infrastructure/database/init/01-roles.sh


def _uuid_pk() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "id", pg.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")
    )


def upgrade() -> None:
    op.create_table(
        "tenant",
        _uuid_pk(),
        sa.Column("slug", sa.String(63), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column(
            "ai_routing_policy", sa.String(20), nullable=False, server_default="private_only"
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("slug", name="uq_tenant_slug"),
        sa.UniqueConstraint("id", name="uq_tenant_id"),
        sa.CheckConstraint("status in ('active','suspended','closed')", name="ck_tenant_status"),
        sa.CheckConstraint(
            "ai_routing_policy in ('cloud_allowed','private_only')", name="ck_tenant_routing"
        ),
    )

    op.create_table(
        "outbox_event",
        _uuid_pk(),
        sa.Column("tenant_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("type", sa.String(120), nullable=False),
        sa.Column("schema_version", sa.Integer, nullable=False, server_default="1"),
        sa.Column("payload", pg.JSONB, nullable=False),
        sa.Column("correlation_id", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_outbox_event_tenant_id_tenant"
        ),
    )
    op.create_index(
        "ix_outbox_event_unpublished",
        "outbox_event",
        ["created_at"],
        postgresql_where=sa.text("published_at IS NULL"),
    )

    op.create_table(
        "inbox_processed",
        sa.Column("consumer", sa.String(120), nullable=False),
        sa.Column("event_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("consumer", "event_id", name="pk_inbox_processed"),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_inbox_processed_tenant_id_tenant"
        ),
    )

    op.create_table(
        "audit_event",
        _uuid_pk(),
        sa.Column("tenant_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("actor_id", pg.UUID(as_uuid=True)),
        sa.Column("actor_kind", sa.String(20), nullable=False),
        sa.Column("action", sa.String(120), nullable=False),
        sa.Column("resource_kind", sa.String(80), nullable=False),
        sa.Column("resource_id", pg.UUID(as_uuid=True)),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("correlation_id", sa.String(128), nullable=False),
        sa.Column("metadata", pg.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("prev_hash", sa.String(64)),
        sa.Column("hash", sa.String(64)),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_audit_event_tenant_id_tenant"
        ),
    )
    op.create_index("ix_audit_event_tenant_time", "audit_event", ["tenant_id", "occurred_at"])

    # --- Row-level security: enabled AND forced on every tenant-owned table ---
    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE POLICY tenant_isolation ON {table}
            USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
            WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
            """
        )

    # --- Least-privilege grants for the non-owner runtime role ---
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON tenant TO {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON outbox_event TO {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT ON inbox_processed TO {APP_ROLE}")
    op.execute(
        f"GRANT SELECT, INSERT ON audit_event TO {APP_ROLE}"
    )  # append-only: no UPDATE/DELETE


def downgrade() -> None:
    for table in ("audit_event", "inbox_processed", "outbox_event", "tenant"):
        op.drop_table(table)
