"""contracts: templates, clause library, contracts, versions, approvals, signatures, obligations

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

APP_ROLE = "trust_app"
TENANT_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
TABLES = (
    "vendor_eligibility_cache",
    "contract_template",
    "clause_library_item",
    "contract",
    "contract_version",
    "contract_party",
    "contract_clause",
    "contract_comment",
    "contract_approval",
    "signature_request",
    "contract_obligation",
    "contract_ai_suggestion",
)
CONTRACT_STATUSES = (
    "draft,in_review,changes_requested,pending_approval,approved,"
    "out_for_signature,partially_signed,executed,declined,"
    "renewing,terminated,expired,voided,archived"
)


def _pk() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "id", pg.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")
    )


def _tenant() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column("tenant_id", pg.UUID(as_uuid=True), sa.ForeignKey("tenant.id"), nullable=False)


def _ts(name: str, **kw):  # type: ignore[no-untyped-def]
    return sa.Column(name, sa.DateTime(timezone=True), **kw)


def _contract_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["contract_id", "tenant_id"],
        ["contract.id", "contract.tenant_id"],
        name=f"fk_{table}_contract_tenant",
    )


def _version_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["contract_version_id", "tenant_id"],
        ["contract_version.id", "contract_version.tenant_id"],
        name=f"fk_{table}_version_tenant",
    )


def upgrade() -> None:
    op.add_column(
        "tenant",
        sa.Column(
            "contract_four_eyes", sa.Boolean, nullable=False, server_default=sa.text("false")
        ),
    )
    op.add_column(
        "tenant",
        sa.Column(
            "contract_approval_threshold",
            sa.Numeric(14, 2),
            nullable=False,
            server_default=sa.text("100000.00"),
        ),
    )

    op.create_table(
        "vendor_eligibility_cache",
        _pk(),
        _tenant(),
        sa.Column("vendor_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("vendor_status", sa.String(30), nullable=False),
        sa.Column("last_event_id", pg.UUID(as_uuid=True)),
        _ts("updated_at", server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "vendor_id", name="uq_vendor_eligibility_tenant_vendor"),
    )

    op.create_table(
        "contract_template",
        _pk(),
        _tenant(),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("contract_type", sa.String(40), nullable=False),
        sa.Column("description", sa.String(1000)),
        sa.Column("body_template", sa.Text, nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("version_no", sa.Integer, nullable=False, server_default="1"),
        sa.Column("created_by", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("approved_by", pg.UUID(as_uuid=True)),
        _ts("approved_at"),
        _ts("created_at", server_default=sa.func.now()),
        _ts("updated_at", server_default=sa.func.now()),
        sa.UniqueConstraint("id", "tenant_id", name="uq_contract_template_id_tenant"),
        sa.CheckConstraint(
            "status in ('draft','approved','retired')", name="ck_contract_template_status"
        ),
    )
    op.create_index("ix_contract_template_tenant", "contract_template", ["tenant_id", "status"])

    op.create_table(
        "clause_library_item",
        _pk(),
        _tenant(),
        sa.Column("key", sa.String(80), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("category", sa.String(60), nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("version_no", sa.Integer, nullable=False, server_default="1"),
        sa.Column("owner_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("created_by", pg.UUID(as_uuid=True), nullable=False),
        _ts("created_at", server_default=sa.func.now()),
        _ts("updated_at", server_default=sa.func.now()),
        sa.UniqueConstraint("id", "tenant_id", name="uq_clause_library_id_tenant"),
        sa.UniqueConstraint("tenant_id", "key", "version_no", name="uq_clause_library_key_ver"),
        sa.CheckConstraint(
            "status in ('draft','approved','retired')", name="ck_clause_library_status"
        ),
    )

    op.create_table(
        "contract",
        _pk(),
        _tenant(),
        sa.Column("vendor_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("contract_type", sa.String(40), nullable=False),
        sa.Column("template_id", pg.UUID(as_uuid=True)),
        sa.Column("parent_contract_id", pg.UUID(as_uuid=True)),
        sa.Column("relationship_kind", sa.String(20), nullable=False, server_default="original"),
        sa.Column("status", sa.String(30), nullable=False, server_default="draft"),
        sa.Column("owner_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("value_amount", sa.Numeric(14, 2)),
        sa.Column("value_currency", sa.String(3)),
        sa.Column("start_on", sa.Date),
        sa.Column("end_on", sa.Date),
        sa.Column("renewal_on", sa.Date),
        sa.Column("notice_days", sa.Integer),
        sa.Column("current_version_id", pg.UUID(as_uuid=True)),
        sa.Column("current_version_no", sa.Integer, nullable=False, server_default="1"),
        sa.Column("vendor_status_flag", sa.String(20), nullable=False, server_default="active"),
        sa.Column("status_reason", sa.String(1000)),
        sa.Column("created_by", pg.UUID(as_uuid=True), nullable=False),
        _ts("created_at", server_default=sa.func.now()),
        _ts("updated_at", server_default=sa.func.now()),
        sa.UniqueConstraint("id", "tenant_id", name="uq_contract_id_tenant"),
        sa.ForeignKeyConstraint(
            ["template_id", "tenant_id"],
            ["contract_template.id", "contract_template.tenant_id"],
            name="fk_contract_template_tenant",
        ),
        sa.ForeignKeyConstraint(
            ["parent_contract_id", "tenant_id"],
            ["contract.id", "contract.tenant_id"],
            name="fk_contract_parent_tenant",
        ),
        sa.CheckConstraint(
            "status in ('" + CONTRACT_STATUSES.replace(",", "','") + "')",
            name="ck_contract_status",
        ),
        sa.CheckConstraint(
            "relationship_kind in ('original','amendment','renewal')",
            name="ck_contract_relationship_kind",
        ),
        sa.CheckConstraint(
            "vendor_status_flag in ('active','suspended','inactive')",
            name="ck_contract_vendor_flag",
        ),
    )
    op.create_index("ix_contract_tenant_status", "contract", ["tenant_id", "status"])
    op.create_index("ix_contract_tenant_vendor", "contract", ["tenant_id", "vendor_id"])
    op.create_index("ix_contract_tenant_renewal", "contract", ["tenant_id", "renewal_on"])

    op.create_table(
        "contract_version",
        _pk(),
        _tenant(),
        sa.Column("contract_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("version_no", sa.Integer, nullable=False),
        sa.Column("body_text", sa.Text, nullable=False),
        sa.Column("summary", sa.String(2000)),
        sa.Column("document_id", pg.UUID(as_uuid=True)),
        sa.Column("document_filename", sa.String(150)),
        sa.Column("document_content_type", sa.String(60)),
        sa.Column("document_size_bytes", sa.Integer),
        sa.Column("document_sha256", sa.String(64)),
        sa.Column("document_status", sa.String(20), nullable=False, server_default="none"),
        sa.Column("scan_result", sa.String(200)),
        sa.Column("analysis_status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("frozen", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("created_by", pg.UUID(as_uuid=True), nullable=False),
        _ts("created_at", server_default=sa.func.now()),
        _contract_fk("contract_version"),
        sa.UniqueConstraint("id", "tenant_id", name="uq_contract_version_id_tenant"),
        sa.UniqueConstraint("contract_id", "version_no", name="uq_contract_version_no"),
        sa.CheckConstraint(
            "document_status in ('none','quarantined','released','rejected')",
            name="ck_contract_version_doc_status",
        ),
        sa.CheckConstraint(
            "analysis_status in ('pending','done','manual_required','failed')",
            name="ck_contract_version_analysis",
        ),
    )

    op.create_table(
        "contract_party",
        _pk(),
        _tenant(),
        sa.Column("contract_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("party_kind", sa.String(30), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("email", sa.String(320)),
        sa.Column("role_label", sa.String(80)),
        sa.Column("vendor_id", pg.UUID(as_uuid=True)),
        _contract_fk("contract_party"),
        sa.CheckConstraint(
            "party_kind in ('organization','vendor','external_signatory')",
            name="ck_contract_party_kind",
        ),
    )

    op.create_table(
        "contract_clause",
        _pk(),
        _tenant(),
        sa.Column("contract_version_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("clause_library_item_id", pg.UUID(as_uuid=True)),
        sa.Column("clause_type", sa.String(60), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column("source", sa.String(30), nullable=False, server_default="human"),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("created_by", pg.UUID(as_uuid=True), nullable=False),
        _ts("created_at", server_default=sa.func.now()),
        _version_fk("contract_clause"),
        sa.ForeignKeyConstraint(
            ["clause_library_item_id", "tenant_id"],
            ["clause_library_item.id", "clause_library_item.tenant_id"],
            name="fk_contract_clause_library_tenant",
        ),
        sa.CheckConstraint(
            "source in ('human','template','ai_suggestion_accepted')",
            name="ck_contract_clause_source",
        ),
        sa.CheckConstraint(
            "status in ('active','flagged','accepted')",
            name="ck_contract_clause_status",
        ),
    )

    op.create_table(
        "contract_comment",
        _pk(),
        _tenant(),
        sa.Column("contract_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("contract_version_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("author_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("body", sa.String(2000), nullable=False),
        sa.Column("resolved", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("resolved_by", pg.UUID(as_uuid=True)),
        _ts("resolved_at"),
        _ts("created_at", server_default=sa.func.now()),
        _contract_fk("contract_comment"),
        _version_fk("contract_comment"),
    )

    op.create_table(
        "contract_approval",
        _pk(),
        _tenant(),
        sa.Column("contract_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("contract_version_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("stage_no", sa.Integer, nullable=False),
        sa.Column("stage_name", sa.String(100), nullable=False),
        sa.Column("required_role", sa.String(80), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("approver_id", pg.UUID(as_uuid=True)),
        sa.Column("comment", sa.String(1000)),
        _ts("decided_at"),
        _ts("created_at", server_default=sa.func.now()),
        _contract_fk("contract_approval"),
        _version_fk("contract_approval"),
        sa.UniqueConstraint(
            "contract_version_id", "stage_no", name="uq_contract_approval_version_stage"
        ),
        sa.CheckConstraint(
            "status in ('pending','approved','rejected')", name="ck_contract_approval_status"
        ),
    )

    op.create_table(
        "signature_request",
        _pk(),
        _tenant(),
        sa.Column("contract_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("contract_version_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("provider", sa.String(40), nullable=False),
        sa.Column("provider_envelope_id", sa.String(120), nullable=False),
        sa.Column("status", sa.String(30), nullable=False, server_default="pending"),
        sa.Column("signers", pg.JSONB, nullable=False),
        sa.Column("evidence_sha256", sa.String(64)),
        sa.Column("evidence_storage_key", sa.String(200)),
        sa.Column("last_callback_nonce", sa.String(128)),
        sa.Column("initiated_by", pg.UUID(as_uuid=True), nullable=False),
        _ts("initiated_at", server_default=sa.func.now()),
        _ts("completed_at"),
        _contract_fk("signature_request"),
        _version_fk("signature_request"),
        sa.UniqueConstraint(
            "provider", "provider_envelope_id", name="uq_signature_provider_envelope"
        ),
        sa.CheckConstraint(
            "status in ('pending','partially_signed','completed','declined','expired','voided')",
            name="ck_signature_request_status",
        ),
    )

    op.create_table(
        "contract_obligation",
        _pk(),
        _tenant(),
        sa.Column("contract_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("description", sa.String(1000)),
        sa.Column("owner_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("due_on", sa.Date, nullable=False),
        sa.Column("recurrence", sa.String(20), nullable=False, server_default="once"),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("evidence_note", sa.String(1000)),
        sa.Column("completed_by", pg.UUID(as_uuid=True)),
        _ts("completed_at"),
        _ts("reminder_sent_at"),
        _ts("created_at", server_default=sa.func.now()),
        _ts("updated_at", server_default=sa.func.now()),
        _contract_fk("contract_obligation"),
        sa.CheckConstraint(
            "recurrence in ('once','monthly','quarterly','annual')",
            name="ck_contract_obligation_recurrence",
        ),
        sa.CheckConstraint(
            "status in ('open','completed','overdue','waived')",
            name="ck_contract_obligation_status",
        ),
    )
    op.create_index(
        "ix_contract_obligation_due", "contract_obligation", ["tenant_id", "status", "due_on"]
    )

    op.create_table(
        "contract_ai_suggestion",
        _pk(),
        _tenant(),
        sa.Column("contract_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("contract_version_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("clause_type", sa.String(60)),
        sa.Column("value", sa.String(1000)),
        sa.Column("severity", sa.String(10), nullable=False, server_default="info"),
        sa.Column("confidence", sa.Float, nullable=False),
        sa.Column("evidence", sa.String(300)),
        sa.Column("method", sa.String(40), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("reviewed_by", pg.UUID(as_uuid=True)),
        _ts("reviewed_at"),
        _ts("created_at", server_default=sa.func.now()),
        _contract_fk("contract_ai_suggestion"),
        _version_fk("contract_ai_suggestion"),
        sa.CheckConstraint(
            "status in ('pending','accepted','rejected')",
            name="ck_contract_ai_suggestion_status",
        ),
    )

    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} "
            f"USING (tenant_id = {TENANT_CTX}) WITH CHECK (tenant_id = {TENANT_CTX})"
        )

    # Step 15 owns the `external_vendor -> contract.read` grant (0002 is frozen to Step 13).
    # ON CONFLICT keeps upgrades idempotent on local dev DBs seeded before 0002 was frozen.
    op.execute(
        sa.text(
            "INSERT INTO role_permission (role_id, permission_key) "
            "SELECT id, 'contract.read' FROM role WHERE key = 'external_vendor' AND tenant_id IS NULL "
            "ON CONFLICT DO NOTHING"
        )
    )

    g = f"GRANT %s ON %s TO {APP_ROLE}"
    for table in TABLES:
        op.execute(g % ("SELECT, INSERT, UPDATE", table))


def downgrade() -> None:
    op.execute(
        "DELETE FROM role_permission "
        "WHERE permission_key = 'contract.read' "
        "AND role_id IN (SELECT id FROM role WHERE key = 'external_vendor' AND tenant_id IS NULL)"
    )
    for table in reversed(TABLES):
        op.drop_table(table)
    op.drop_column("tenant", "contract_approval_threshold")
    op.drop_column("tenant", "contract_four_eyes")
