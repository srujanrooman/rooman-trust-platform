"""vendor onboarding: vendor, contact, checklist, document, AI suggestion, risk assessment

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

APP_ROLE = "trust_app"
TENANT_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
TABLES = (
    "vendor",
    "vendor_contact",
    "checklist_item",
    "vendor_document",
    "ai_suggestion",
    "risk_assessment",
)
NEW_PERMS = {
    "vendor.submit": "Submit own vendor onboarding (external vendor user)",
    "vendor.profile.update": "Update own vendor profile (external vendor user)",
}
VENDOR_STATUSES = (
    "draft,invited,onboarding,submitted,in_review,changes_requested,"
    "active,suspended,rejected,archived"
)


def _pk() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "id", pg.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")
    )


def _tenant() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column("tenant_id", pg.UUID(as_uuid=True), sa.ForeignKey("tenant.id"), nullable=False)


def _ts(name: str, **kw):  # type: ignore[no-untyped-def]
    return sa.Column(name, sa.DateTime(timezone=True), **kw)


def _vendor_fk(table: str) -> sa.ForeignKeyConstraint:
    # Composite FK keeps every child row in the same tenant as its vendor, even without RLS.
    return sa.ForeignKeyConstraint(
        ["vendor_id", "tenant_id"],
        ["vendor.id", "vendor.tenant_id"],
        name=f"fk_{table}_vendor_tenant",
    )


def upgrade() -> None:
    op.add_column(
        "tenant",
        sa.Column("vendor_four_eyes", sa.Boolean, nullable=False, server_default=sa.text("false")),
    )
    op.add_column("invitation", sa.Column("vendor_id", pg.UUID(as_uuid=True)))

    op.create_table(
        "vendor",
        _pk(),
        _tenant(),
        sa.Column("legal_name", sa.String(300), nullable=False),
        sa.Column("display_name", sa.String(300)),
        sa.Column("category", sa.String(100)),
        sa.Column("country", sa.String(2)),
        sa.Column("risk_tier", sa.String(10)),
        sa.Column("status", sa.String(30), nullable=False, server_default="draft"),
        sa.Column("tax_id_hash", sa.String(64)),
        sa.Column("tax_id_last4", sa.String(4)),
        sa.Column("status_reason", sa.String(1000)),
        sa.Column("created_by", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("decided_by", pg.UUID(as_uuid=True)),
        sa.Column("last_verified_by", pg.UUID(as_uuid=True)),
        _ts("submitted_at"),
        _ts("decided_at"),
        _ts("created_at", server_default=sa.func.now()),
        _ts("updated_at", server_default=sa.func.now()),
        sa.UniqueConstraint("id", "tenant_id", name="uq_vendor_id_tenant"),
        sa.CheckConstraint(
            "status in ('" + VENDOR_STATUSES.replace(",", "','") + "')", name="ck_vendor_status"
        ),
        sa.CheckConstraint("risk_tier in ('low','medium','high')", name="ck_vendor_risk_tier"),
    )
    op.create_index("ix_vendor_tenant_status", "vendor", ["tenant_id", "status"])
    op.create_index("ix_vendor_tenant_taxhash", "vendor", ["tenant_id", "tax_id_hash"])

    op.create_table(
        "vendor_contact",
        _pk(),
        _tenant(),
        sa.Column("vendor_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("phone", sa.String(40)),
        sa.Column("is_primary", sa.Boolean, nullable=False, server_default=sa.text("true")),
        _vendor_fk("vendor_contact"),
    )

    op.create_table(
        "vendor_document",
        _pk(),
        _tenant(),
        sa.Column("vendor_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("doc_type", sa.String(60), nullable=False),
        sa.Column("filename", sa.String(150), nullable=False),
        sa.Column("content_type", sa.String(60), nullable=False),
        sa.Column("size_bytes", sa.Integer, nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="quarantined"),
        sa.Column("scan_result", sa.String(200)),
        sa.Column("analysis_status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("uploaded_by", pg.UUID(as_uuid=True), nullable=False),
        _ts("created_at", server_default=sa.func.now()),
        _vendor_fk("vendor_document"),
        sa.UniqueConstraint("id", "tenant_id", name="uq_vendor_document_id_tenant"),
        sa.CheckConstraint(
            "status in ('quarantined','released','rejected')", name="ck_vendor_document_status"
        ),
        sa.CheckConstraint(
            "analysis_status in ('pending','done','manual_required','failed')",
            name="ck_vendor_document_analysis",
        ),
    )
    op.create_index("ix_vendor_document_vendor", "vendor_document", ["tenant_id", "vendor_id"])

    op.create_table(
        "checklist_item",
        _pk(),
        _tenant(),
        sa.Column("vendor_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("requirement_key", sa.String(60), nullable=False),
        sa.Column("mandatory", sa.Boolean, nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("document_id", pg.UUID(as_uuid=True)),
        sa.Column("verified_by", pg.UUID(as_uuid=True)),
        sa.Column("note", sa.String(1000)),
        _ts("verified_at"),
        sa.Column("expires_on", sa.Date),
        _vendor_fk("checklist_item"),
        sa.ForeignKeyConstraint(
            ["document_id", "tenant_id"],
            ["vendor_document.id", "vendor_document.tenant_id"],
            name="fk_checklist_item_document_tenant",
        ),
        sa.UniqueConstraint("vendor_id", "requirement_key", name="uq_checklist_vendor_req"),
        sa.CheckConstraint(
            "status in ('pending','submitted','verified','rejected','waived')",
            name="ck_checklist_item_status",
        ),
    )

    op.create_table(
        "ai_suggestion",
        _pk(),
        _tenant(),
        sa.Column("vendor_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("document_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("value", sa.String(500)),
        sa.Column("severity", sa.String(10), nullable=False, server_default="info"),
        sa.Column("confidence", sa.Float, nullable=False),
        sa.Column("evidence", sa.String(300)),
        sa.Column("method", sa.String(40), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("reviewed_by", pg.UUID(as_uuid=True)),
        _ts("reviewed_at"),
        _ts("created_at", server_default=sa.func.now()),
        _vendor_fk("ai_suggestion"),
        sa.ForeignKeyConstraint(
            ["document_id", "tenant_id"],
            ["vendor_document.id", "vendor_document.tenant_id"],
            name="fk_ai_suggestion_document_tenant",
        ),
        sa.CheckConstraint(
            "status in ('pending','accepted','rejected')", name="ck_ai_suggestion_status"
        ),
    )

    op.create_table(
        "risk_assessment",
        _pk(),
        _tenant(),
        sa.Column("vendor_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("score", sa.Integer, nullable=False),
        sa.Column("tier", sa.String(10), nullable=False),
        sa.Column("factors", pg.JSONB, nullable=False),
        sa.Column("method", sa.String(40), nullable=False),
        sa.Column("created_by", pg.UUID(as_uuid=True), nullable=False),
        _ts("created_at", server_default=sa.func.now()),
        _vendor_fk("risk_assessment"),
    )

    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} "
            f"USING (tenant_id = {TENANT_CTX}) WITH CHECK (tenant_id = {TENANT_CTX})"
        )

    # Permissions/roles. 0002 seeds from the live catalogue, so a fresh install may already hold
    # these rows; ON CONFLICT keeps upgrades from 0002-as-released and fresh installs identical.
    for key, desc in NEW_PERMS.items():
        op.execute(
            sa.text(
                "INSERT INTO permission (key, description) VALUES (:k, :d) ON CONFLICT DO NOTHING"
            ).bindparams(k=key, d=desc)
        )
    grants = {
        "tenant_admin": ["vendor.submit", "vendor.profile.update"],
        "external_vendor": ["vendor.read", "vendor.submit", "vendor.profile.update"],
    }
    for role, perms in grants.items():
        for p in perms:
            op.execute(
                sa.text(
                    "INSERT INTO role_permission (role_id, permission_key) "
                    "SELECT id, :p FROM role WHERE key = :r AND tenant_id IS NULL "
                    "ON CONFLICT DO NOTHING"
                ).bindparams(p=p, r=role)
            )

    g = f"GRANT %s ON %s TO {APP_ROLE}"
    for privs, table in (
        ("SELECT, INSERT, UPDATE", "vendor"),
        ("SELECT, INSERT, UPDATE", "vendor_contact"),
        ("SELECT, INSERT, UPDATE", "checklist_item"),
        ("SELECT, INSERT, UPDATE", "vendor_document"),
        ("SELECT, INSERT, UPDATE", "ai_suggestion"),
        ("SELECT, INSERT", "risk_assessment"),
    ):
        op.execute(g % (privs, table))


def downgrade() -> None:
    op.execute(
        "DELETE FROM role_permission WHERE permission_key IN ('vendor.submit','vendor.profile.update')"
    )
    op.execute("DELETE FROM permission WHERE key IN ('vendor.submit','vendor.profile.update')")
    for table in (
        "risk_assessment",
        "ai_suggestion",
        "checklist_item",
        "vendor_document",
        "vendor_contact",
        "vendor",
    ):
        op.drop_table(table)
    op.drop_column("invitation", "vendor_id")
    op.drop_column("tenant", "vendor_four_eyes")
