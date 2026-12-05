"""forms: form builder, immutable versions, submissions, history, attachments, advisory AI

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-06
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

APP_ROLE = "trust_app"
TENANT_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
TABLES = (
    "form",
    "form_version",
    "form_submission",
    "form_submission_history",
    "form_attachment",
    "form_ai_suggestion",
)
SUBMISSION_STATUSES = "('draft','submitted','returned_for_changes','accepted','rejected')"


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
        "form",
        _pk(),
        _tenant(),
        sa.Column("key", sa.String(80), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("description", sa.String(1000)),
        sa.Column("category", sa.String(60), nullable=False, server_default="general"),
        sa.Column("audience", sa.String(20), nullable=False, server_default="internal"),
        sa.Column("is_template", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("current_version_no", sa.Integer, nullable=False, server_default="1"),
        sa.Column("current_version_id", pg.UUID(as_uuid=True)),
        sa.Column("created_by", pg.UUID(as_uuid=True), nullable=False),
        _ts("created_at", server_default=sa.func.now()),
        _ts("updated_at", server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "key", name="uq_form_tenant_key"),
        sa.UniqueConstraint("id", "tenant_id", name="uq_form_id_tenant"),
        sa.CheckConstraint("audience in ('internal','external','both')", name="ck_form_audience"),
        sa.CheckConstraint("status in ('draft','published','archived')", name="ck_form_status"),
    )
    op.create_index("ix_form_tenant_status", "form", ["tenant_id", "status"])

    op.create_table(
        "form_version",
        _pk(),
        _tenant(),
        sa.Column("form_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("version_no", sa.Integer, nullable=False),
        sa.Column("schema", pg.JSONB, nullable=False),
        sa.Column("immutable", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("published_by", pg.UUID(as_uuid=True)),
        _ts("published_at"),
        sa.Column("created_by", pg.UUID(as_uuid=True), nullable=False),
        _ts("created_at", server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["form_id", "tenant_id"],
            ["form.id", "form.tenant_id"],
            name="fk_form_version_form_tenant",
        ),
        sa.UniqueConstraint("form_id", "version_no", name="uq_form_version_no"),
        sa.UniqueConstraint("id", "tenant_id", name="uq_form_version_id_tenant"),
        sa.UniqueConstraint("id", "form_id", "tenant_id", name="uq_form_version_id_form_tenant"),
    )

    # Deferred circular FK guarantees form.current_version_id belongs to the same form & tenant.
    op.create_foreign_key(
        "fk_form_current_version",
        "form",
        "form_version",
        ["current_version_id", "id", "tenant_id"],
        ["id", "form_id", "tenant_id"],
        deferrable=True,
        initially="DEFERRED",
    )

    op.create_table(
        "form_submission",
        _pk(),
        _tenant(),
        sa.Column("form_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("form_version_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("submitter_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("vendor_id", pg.UUID(as_uuid=True)),
        sa.Column("status", sa.String(30), nullable=False, server_default="draft"),
        sa.Column("answers", pg.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        _ts("submitted_at"),
        sa.Column("decided_by", pg.UUID(as_uuid=True)),
        _ts("decided_at"),
        _ts("created_at", server_default=sa.func.now()),
        _ts("updated_at", server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["form_version_id", "form_id", "tenant_id"],
            ["form_version.id", "form_version.form_id", "form_version.tenant_id"],
            name="fk_form_submission_version_form_tenant",
        ),
        sa.UniqueConstraint("id", "tenant_id", name="uq_form_submission_id_tenant"),
        sa.UniqueConstraint(
            "id",
            "form_id",
            "form_version_id",
            "tenant_id",
            name="uq_form_submission_id_form_version_tenant",
        ),
        sa.CheckConstraint(f"status in {SUBMISSION_STATUSES}", name="ck_form_submission_status"),
    )
    op.create_index(
        "ix_form_submission_tenant_form_status",
        "form_submission",
        ["tenant_id", "form_id", "status"],
    )
    op.create_index(
        "ix_form_submission_tenant_vendor", "form_submission", ["tenant_id", "vendor_id"]
    )
    op.create_index(
        "ix_form_submission_tenant_submitter", "form_submission", ["tenant_id", "submitter_id"]
    )

    op.create_table(
        "form_submission_history",
        _pk(),
        _tenant(),
        sa.Column("submission_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("from_status", sa.String(30)),
        sa.Column("to_status", sa.String(30), nullable=False),
        sa.Column("actor_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("actor_kind", sa.String(20), nullable=False, server_default="human"),
        sa.Column("reason", sa.String(1000)),
        _ts("created_at", nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["submission_id", "tenant_id"],
            ["form_submission.id", "form_submission.tenant_id"],
            name="fk_form_submission_history_sub_tenant",
        ),
        sa.CheckConstraint(f"to_status in {SUBMISSION_STATUSES}", name="ck_form_history_to_status"),
        sa.CheckConstraint("actor_kind in ('human','system','ai')", name="ck_form_history_actor"),
    )
    op.create_index(
        "ix_form_submission_history_sub",
        "form_submission_history",
        ["tenant_id", "submission_id", "created_at"],
    )

    # Append-only trigger for form_submission_history (defence in depth alongside SELECT/INSERT grants).
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_form_submission_history_mutation()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'form_submission_history is append-only';
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_form_submission_history_immutable
        BEFORE UPDATE OR DELETE ON form_submission_history
        FOR EACH ROW EXECUTE FUNCTION prevent_form_submission_history_mutation();
        """
    )

    op.create_table(
        "form_attachment",
        _pk(),
        _tenant(),
        sa.Column("submission_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("field_key", sa.String(80), nullable=False),
        sa.Column("storage_key", sa.String(200), nullable=False),
        sa.Column("filename", sa.String(150), nullable=False),
        sa.Column("content_type", sa.String(60), nullable=False),
        sa.Column("size_bytes", sa.Integer, nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="quarantined"),
        sa.Column("scan_result", sa.String(200)),
        sa.Column("uploaded_by", pg.UUID(as_uuid=True), nullable=False),
        _ts("created_at", server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["submission_id", "tenant_id"],
            ["form_submission.id", "form_submission.tenant_id"],
            name="fk_form_attachment_sub_tenant",
        ),
        sa.CheckConstraint(
            "status in ('quarantined','released','rejected')", name="ck_form_attachment_status"
        ),
        sa.CheckConstraint("size_bytes > 0", name="ck_form_attachment_size"),
    )
    op.create_index("ix_form_attachment_sub", "form_attachment", ["tenant_id", "submission_id"])

    op.create_table(
        "form_ai_suggestion",
        _pk(),
        _tenant(),
        sa.Column("form_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("form_version_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("submission_id", pg.UUID(as_uuid=True)),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("field_key", sa.String(80)),
        sa.Column("value", sa.String(1000)),
        sa.Column("severity", sa.String(10), nullable=False, server_default="info"),
        sa.Column("confidence", sa.Float, nullable=False),
        sa.Column("evidence", sa.String(300)),
        sa.Column("method", sa.String(40), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("reviewed_by", pg.UUID(as_uuid=True)),
        _ts("reviewed_at"),
        _ts("created_at", server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["form_version_id", "form_id", "tenant_id"],
            ["form_version.id", "form_version.form_id", "form_version.tenant_id"],
            name="fk_form_ai_version_form_tenant",
        ),
        sa.ForeignKeyConstraint(
            ["submission_id", "form_id", "form_version_id", "tenant_id"],
            [
                "form_submission.id",
                "form_submission.form_id",
                "form_submission.form_version_id",
                "form_submission.tenant_id",
            ],
            name="fk_form_ai_submission_form_version_tenant",
        ),
        sa.CheckConstraint("confidence >= 0.0 AND confidence <= 1.0", name="ck_form_ai_conf"),
        sa.CheckConstraint("severity in ('info','warn')", name="ck_form_ai_severity"),
        sa.CheckConstraint("status in ('pending','accepted','rejected')", name="ck_form_ai_status"),
    )

    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} "
            f"USING (tenant_id = {TENANT_CTX}) WITH CHECK (tenant_id = {TENANT_CTX})"
        )

    # Step 16 introduces `form.review` without modifying frozen migrations 0001-0004.
    op.execute(
        sa.text(
            "INSERT INTO permission (key, description) "
            "VALUES ('form.review', 'Review, accept, return or reject form submissions') "
            "ON CONFLICT DO NOTHING"
        )
    )
    for role_key in ("tenant_admin", "compliance_officer", "procurement_manager"):
        op.execute(
            sa.text(
                "INSERT INTO role_permission (role_id, permission_key) "
                "SELECT id, 'form.review' FROM role WHERE key = :r AND tenant_id IS NULL "
                "ON CONFLICT DO NOTHING"
            ).bindparams(r=role_key)
        )

    g = f"GRANT %s ON %s TO {APP_ROLE}"
    for privs, table in (
        ("SELECT, INSERT, UPDATE", "form"),
        ("SELECT, INSERT, UPDATE", "form_version"),
        ("SELECT, INSERT, UPDATE", "form_submission"),
        ("SELECT, INSERT", "form_submission_history"),
        ("SELECT, INSERT, UPDATE", "form_attachment"),
        ("SELECT, INSERT, UPDATE", "form_ai_suggestion"),
    ):
        op.execute(g % (privs, table))


def downgrade() -> None:
    op.execute("DELETE FROM role_permission WHERE permission_key = 'form.review'")
    op.execute("DELETE FROM permission WHERE key = 'form.review'")
    op.execute(
        "DROP TRIGGER IF EXISTS trg_form_submission_history_immutable ON form_submission_history"
    )
    op.execute("DROP FUNCTION IF EXISTS prevent_form_submission_history_mutation()")
    op.drop_constraint("fk_form_current_version", "form", type_="foreignkey")
    for table in reversed(TABLES):
        op.drop_table(table)
