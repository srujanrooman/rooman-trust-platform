"""privacy_compliance: retention rules, RoPA, legal holds, DSARs, dry-run assessments, controls, evidence + RLS

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-09
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

APP_ROLE = "trust_app"
TENANT_CTX = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"

MUTABLE_TABLES = (
    "retention_rule",
    "processing_record",
    "legal_hold",
    "privacy_request",
    "deletion_assessment",
    "compliance_control",
    "evidence_item",
)
APPEND_ONLY_TABLES = (
    "legal_hold_event",
    "privacy_request_event",
)
ALL_TABLES = (
    "retention_rule",
    "processing_record",
    "legal_hold",
    "legal_hold_event",
    "privacy_request",
    "privacy_request_event",
    "deletion_assessment",
    "compliance_control",
    "evidence_item",
)

NEW_PERMISSIONS: tuple[tuple[str, str], ...] = (
    (
        "privacy.read",
        "Read privacy requests, legal holds, retention rules, RoPA, controls, and evidence",
    ),
    ("privacy.hold.manage", "Place and release legal holds"),
    ("privacy.retention.manage", "Manage retention rules and run dry-run deletion assessments"),
    ("privacy.inventory.manage", "Manage processing records (RoPA)"),
    ("privacy.evidence.manage", "Manage compliance controls and upload or verify evidence"),
)
NEW_PERM_KEYS: tuple[str, ...] = tuple(k for k, _ in NEW_PERMISSIONS)

ROLE_PERM_ADDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "compliance_officer",
        (
            "privacy.read",
            "privacy.hold.manage",
            "privacy.retention.manage",
            "privacy.inventory.manage",
            "privacy.evidence.manage",
        ),
    ),
    ("auditor", ("privacy.read",)),
    ("tenant_admin", ("privacy.read",)),
)


def _pk() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "id",
        pg.UUID(as_uuid=True),
        primary_key=True,
        server_default=sa.text("gen_random_uuid()"),
    )


def _tenant() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "tenant_id",
        pg.UUID(as_uuid=True),
        sa.ForeignKey("tenant.id", ondelete="RESTRICT"),
        nullable=False,
    )


def _ts(name: str, *, nullable: bool = False, server_default: object = None) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        nullable=nullable,
        server_default=server_default,  # type: ignore[arg-type]
    )


def upgrade() -> None:
    # 1. retention_rule
    op.create_table(
        "retention_rule",
        _pk(),
        _tenant(),
        sa.Column("rule_key", sa.String(80), nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("module_scope", sa.String(40), nullable=False),
        sa.Column("data_class", sa.String(40), nullable=False),
        sa.Column("anchor_event", sa.String(60), nullable=False),
        sa.Column("retention_days", sa.Integer, nullable=False),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("priority", sa.Integer, nullable=False, server_default="100"),
        _ts("effective_from", nullable=False),
        _ts("effective_to", nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("created_by", pg.UUID(as_uuid=True), nullable=False),
        _ts("created_at", nullable=False),
        sa.UniqueConstraint("tenant_id", "id", name="uq_retention_rule_tenant_id"),
        sa.UniqueConstraint(
            "tenant_id", "rule_key", "version", name="uq_retention_rule_tenant_key_version"
        ),
        sa.CheckConstraint("version >= 1", name="ck_retention_rule_version"),
        sa.CheckConstraint("retention_days > 0", name="ck_retention_rule_days"),
        sa.CheckConstraint("priority >= 0", name="ck_retention_rule_priority"),
        sa.CheckConstraint(
            "module_scope IN ('vendors', 'contracts', 'forms', 'documents', 'all')",
            name="ck_retention_rule_module_scope",
        ),
        sa.CheckConstraint(
            "(module_scope = 'vendors' AND anchor_event IN ('vendor_decided', 'vendor_offboarded')) "
            "OR (module_scope = 'contracts' AND anchor_event IN ('contract_terminated', 'contract_expired')) "
            "OR (module_scope = 'forms' AND anchor_event IN ('submission_submitted', 'submission_decided')) "
            "OR (module_scope = 'documents' AND anchor_event IN ('extraction_deactivated')) "
            "OR (module_scope = 'all' AND anchor_event IN ('owner_adapter_lifecycle'))",
            name="ck_retention_rule_anchor_event",
        ),
        sa.CheckConstraint(
            "action IN ('archive', 'anonymize', 'delete')",
            name="ck_retention_rule_action",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'active', 'superseded', 'retired')",
            name="ck_retention_rule_status",
        ),
        sa.CheckConstraint(
            "effective_to IS NULL OR effective_to > effective_from",
            name="ck_retention_rule_effective_window",
        ),
    )
    op.create_index(
        "ix_retention_rule_scope_class_status",
        "retention_rule",
        ["tenant_id", "module_scope", "data_class", "status"],
    )
    op.create_index(
        "uq_retention_rule_active_key",
        "retention_rule",
        ["tenant_id", "rule_key"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )

    # 2. processing_record
    op.create_table(
        "processing_record",
        _pk(),
        _tenant(),
        sa.Column("record_key", sa.String(80), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("purpose", sa.Text, nullable=False),
        sa.Column("lawful_basis", sa.String(40), nullable=False),
        sa.Column("lawful_basis_notes", sa.Text, nullable=True),
        sa.Column("consent_mechanism", sa.String(200), nullable=True),
        sa.Column("data_categories", pg.JSONB, nullable=False),
        sa.Column("data_subjects", pg.JSONB, nullable=False),
        sa.Column("data_classification", sa.String(20), nullable=False),
        sa.Column("owner_department", sa.String(120), nullable=False),
        sa.Column("cloud_ai_eligible", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column(
            "cross_border_transfer", sa.Boolean, nullable=False, server_default=sa.text("false")
        ),
        sa.Column("transfer_safeguards", sa.Text, nullable=True),
        sa.Column("retention_rule_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("created_by", pg.UUID(as_uuid=True), nullable=False),
        _ts("created_at", nullable=False),
        _ts("updated_at", nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "retention_rule_id"],
            ["retention_rule.tenant_id", "retention_rule.id"],
            name="fk_processing_record_retention_rule_tenant",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("tenant_id", "id", name="uq_processing_record_tenant_id"),
        sa.UniqueConstraint("tenant_id", "record_key", name="uq_processing_record_tenant_key"),
        sa.CheckConstraint(
            "lawful_basis IN ('consent', 'contract', 'legal_obligation', 'vital_interests', 'public_task', 'legitimate_interests')",
            name="ck_processing_record_lawful_basis",
        ),
        sa.CheckConstraint(
            "data_classification IN ('public', 'internal', 'confidential', 'restricted')",
            name="ck_processing_record_classification",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'active', 'retired')",
            name="ck_processing_record_status",
        ),
    )
    op.create_index(
        "ix_processing_record_status_class",
        "processing_record",
        ["tenant_id", "status", "data_classification"],
    )
    op.create_index(
        "ix_processing_record_retention_rule",
        "processing_record",
        ["tenant_id", "retention_rule_id"],
    )

    # 3. legal_hold
    op.create_table(
        "legal_hold",
        _pk(),
        _tenant(),
        sa.Column("hold_code", sa.String(80), nullable=False),
        sa.Column("scope_module", sa.String(40), nullable=False),
        sa.Column("scope_subject_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("scope_subject_ref", sa.String(200), nullable=True),
        sa.Column("reason_code", sa.String(60), nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("placed_by", pg.UUID(as_uuid=True), nullable=False),
        _ts("placed_at", nullable=False),
        sa.Column("released_by", pg.UUID(as_uuid=True), nullable=True),
        _ts("released_at", nullable=True),
        sa.Column("release_reason", sa.Text, nullable=True),
        sa.UniqueConstraint("tenant_id", "id", name="uq_legal_hold_tenant_id"),
        sa.UniqueConstraint("tenant_id", "hold_code", name="uq_legal_hold_tenant_code"),
        sa.CheckConstraint(
            "scope_module IN ('vendors', 'contracts', 'forms', 'documents', 'all')",
            name="ck_legal_hold_scope_module",
        ),
        sa.CheckConstraint(
            "(scope_subject_id IS NULL AND scope_subject_ref IS NULL) "
            "OR (scope_subject_id IS NOT NULL AND scope_subject_ref IS NULL AND scope_module <> 'all') "
            "OR (scope_subject_id IS NULL AND scope_subject_ref IS NOT NULL AND length(btrim(scope_subject_ref)) > 0)",
            name="ck_legal_hold_subject_scope",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'released')",
            name="ck_legal_hold_status",
        ),
        sa.CheckConstraint(
            "(status = 'active' AND released_by IS NULL AND released_at IS NULL AND release_reason IS NULL) "
            "OR (status = 'released' AND released_by IS NOT NULL AND released_at IS NOT NULL "
            "AND release_reason IS NOT NULL AND length(btrim(release_reason)) > 0)",
            name="ck_legal_hold_release_fields",
        ),
    )
    op.create_index(
        "ix_legal_hold_active_scope",
        "legal_hold",
        ["tenant_id", "status", "scope_module", "scope_subject_id"],
    )

    # 4. legal_hold_event (append-only)
    op.create_table(
        "legal_hold_event",
        _pk(),
        _tenant(),
        sa.Column("hold_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(30), nullable=False),
        sa.Column("actor_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("actor_kind", sa.String(20), nullable=False),
        sa.Column("reason_code", sa.String(60), nullable=False),
        sa.Column("notes", sa.Text, nullable=True),
        sa.Column("scope_snapshot_json", pg.JSONB, nullable=False),
        _ts("occurred_at", nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "hold_id"],
            ["legal_hold.tenant_id", "legal_hold.id"],
            name="fk_legal_hold_event_hold_tenant",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "event_type IN ('placed', 'released')",
            name="ck_legal_hold_event_type",
        ),
    )
    op.create_index(
        "ix_legal_hold_event_hold_time",
        "legal_hold_event",
        ["tenant_id", "hold_id", "occurred_at"],
    )
    op.execute(
        """
        CREATE FUNCTION prevent_legal_hold_event_mutation() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'legal_hold_event is append-only';
        END;
        $$ LANGUAGE plpgsql;
        CREATE TRIGGER trg_legal_hold_event_immutable
            BEFORE UPDATE OR DELETE ON legal_hold_event
            FOR EACH ROW EXECUTE FUNCTION prevent_legal_hold_event_mutation();
        """
    )

    # 5. privacy_request
    op.create_table(
        "privacy_request",
        _pk(),
        _tenant(),
        sa.Column("request_number", sa.String(80), nullable=False),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("subject_ref", sa.String(200), nullable=False),
        sa.Column("subject_email", sa.String(320), nullable=True),
        sa.Column("requester_name", sa.String(200), nullable=True),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("identity_verified_by", pg.UUID(as_uuid=True), nullable=True),
        _ts("identity_verified_at", nullable=True),
        sa.Column("verification_method", sa.String(60), nullable=True),
        sa.Column("verification_notes", sa.Text, nullable=True),
        _ts("due_at", nullable=True),
        sa.Column(
            "legal_hold_blocked", sa.Boolean, nullable=False, server_default=sa.text("false")
        ),
        sa.Column(
            "blocking_hold_ids", pg.JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column("fulfilment_scope_json", pg.JSONB, nullable=True),
        sa.Column("fulfilment_evidence_ref", sa.String(500), nullable=True),
        sa.Column("reason_code", sa.String(60), nullable=True),
        sa.Column("outcome_reason", sa.Text, nullable=True),
        sa.Column("closed_outcome", sa.String(30), nullable=True),
        sa.Column("created_by", pg.UUID(as_uuid=True), nullable=False),
        _ts("created_at", nullable=False),
        _ts("updated_at", nullable=False),
        _ts("closed_at", nullable=True),
        sa.UniqueConstraint("tenant_id", "id", name="uq_privacy_request_tenant_id"),
        sa.UniqueConstraint("tenant_id", "request_number", name="uq_privacy_request_tenant_number"),
        sa.CheckConstraint(
            "kind IN ('access', 'erasure', 'rectification', 'portability', 'restriction')",
            name="ck_privacy_request_kind",
        ),
        sa.CheckConstraint(
            "status IN ('received', 'identity_verified', 'in_progress', 'fulfilled', 'partially_fulfilled', 'rejected', 'closed')",
            name="ck_privacy_request_status",
        ),
        sa.CheckConstraint(
            "reason_code IS NULL OR reason_code IN ("
            "'IDENTITY_UNVERIFIED', 'DUPLICATE_REQUEST', 'EXEMPT_STATUTORY', "
            "'LEGAL_HOLD_ACTIVE', 'EXCESSIVE_OR_UNFOUNDED', 'SUBJECT_NOT_FOUND', 'REQUEST_WITHDRAWN')",
            name="ck_privacy_request_reason_code",
        ),
        sa.CheckConstraint(
            "closed_outcome IS NULL OR closed_outcome IN ('fulfilled', 'partially_fulfilled', 'rejected')",
            name="ck_privacy_request_closed_outcome",
        ),
        sa.CheckConstraint(
            """
            CASE
              WHEN jsonb_typeof(blocking_hold_ids) <> 'array' THEN FALSE
              WHEN legal_hold_blocked = FALSE AND jsonb_array_length(blocking_hold_ids) = 0 THEN TRUE
              WHEN legal_hold_blocked = TRUE AND kind = 'erasure' AND jsonb_array_length(blocking_hold_ids) > 0 THEN TRUE
              ELSE FALSE
            END
            """,
            name="ck_privacy_request_hold_blocking",
        ),
        sa.CheckConstraint(
            """
            fulfilment_scope_json IS NULL OR (
              CASE
                WHEN jsonb_typeof(fulfilment_scope_json) <> 'object' THEN FALSE
                WHEN (fulfilment_scope_json ? 'mode') IS NOT TRUE
                  OR jsonb_typeof(fulfilment_scope_json -> 'mode') <> 'string'
                  OR (fulfilment_scope_json ->> 'mode') IS DISTINCT FROM 'manual_documented' THEN FALSE
                WHEN (fulfilment_scope_json ? 'modules_covered') IS NOT TRUE
                  OR (CASE WHEN jsonb_typeof(fulfilment_scope_json -> 'modules_covered') = 'array'
                           THEN jsonb_array_length(fulfilment_scope_json -> 'modules_covered') > 0
                           ELSE FALSE END) IS NOT TRUE THEN FALSE
                WHEN (fulfilment_scope_json ? 'actions_recorded') IS NOT TRUE
                  OR (CASE WHEN jsonb_typeof(fulfilment_scope_json -> 'actions_recorded') = 'array'
                           THEN jsonb_array_length(fulfilment_scope_json -> 'actions_recorded') > 0
                           ELSE FALSE END) IS NOT TRUE THEN FALSE
                WHEN (fulfilment_scope_json ? 'hold_checked') IS NOT TRUE
                  OR jsonb_typeof(fulfilment_scope_json -> 'hold_checked') <> 'boolean' THEN FALSE
                WHEN (fulfilment_scope_json ? 'blocking_hold_ids') IS NOT TRUE
                  OR jsonb_typeof(fulfilment_scope_json -> 'blocking_hold_ids') <> 'array' THEN FALSE
                WHEN (fulfilment_scope_json -> 'blocking_hold_ids') IS DISTINCT FROM blocking_hold_ids THEN FALSE
                ELSE TRUE
              END
            )
            """,
            name="ck_privacy_request_fulfilment_scope",
        ),
        sa.CheckConstraint(
            """
            CASE status
              WHEN 'received' THEN
                identity_verified_by IS NULL AND identity_verified_at IS NULL AND verification_method IS NULL
                AND legal_hold_blocked = FALSE AND reason_code IS DISTINCT FROM 'LEGAL_HOLD_ACTIVE'
                AND closed_outcome IS NULL AND closed_at IS NULL
              WHEN 'identity_verified' THEN
                identity_verified_by IS NOT NULL AND identity_verified_at IS NOT NULL AND verification_method IS NOT NULL
                AND legal_hold_blocked = FALSE AND reason_code IS DISTINCT FROM 'LEGAL_HOLD_ACTIVE'
                AND closed_outcome IS NULL AND closed_at IS NULL
              WHEN 'in_progress' THEN
                identity_verified_by IS NOT NULL AND identity_verified_at IS NOT NULL AND verification_method IS NOT NULL
                AND legal_hold_blocked = FALSE AND reason_code IS DISTINCT FROM 'LEGAL_HOLD_ACTIVE'
                AND closed_outcome IS NULL AND closed_at IS NULL
              WHEN 'fulfilled' THEN
                identity_verified_by IS NOT NULL AND identity_verified_at IS NOT NULL AND verification_method IS NOT NULL
                AND fulfilment_evidence_ref IS NOT NULL AND length(btrim(fulfilment_evidence_ref)) > 0
                AND fulfilment_scope_json IS NOT NULL
                AND legal_hold_blocked = FALSE
                AND reason_code IS DISTINCT FROM 'LEGAL_HOLD_ACTIVE'
                AND closed_outcome IS NULL AND closed_at IS NULL
              WHEN 'partially_fulfilled' THEN
                identity_verified_by IS NOT NULL AND identity_verified_at IS NOT NULL AND verification_method IS NOT NULL
                AND fulfilment_evidence_ref IS NOT NULL AND length(btrim(fulfilment_evidence_ref)) > 0
                AND fulfilment_scope_json IS NOT NULL
                AND outcome_reason IS NOT NULL AND length(btrim(outcome_reason)) > 0
                AND (CASE WHEN legal_hold_blocked = TRUE
                          THEN (kind = 'erasure' AND reason_code = 'LEGAL_HOLD_ACTIVE')
                          ELSE (reason_code IS DISTINCT FROM 'LEGAL_HOLD_ACTIVE') END)
                AND closed_outcome IS NULL AND closed_at IS NULL
              WHEN 'rejected' THEN
                reason_code IS NOT NULL
                AND outcome_reason IS NOT NULL AND length(btrim(outcome_reason)) > 0
                AND (CASE WHEN reason_code = 'LEGAL_HOLD_ACTIVE'
                          THEN (kind = 'erasure' AND legal_hold_blocked = TRUE)
                          ELSE legal_hold_blocked = FALSE END)
                AND closed_outcome IS NULL AND closed_at IS NULL
              WHEN 'closed' THEN
                CASE
                  WHEN closed_at IS NULL OR closed_outcome IS NULL THEN FALSE
                  WHEN closed_outcome = 'fulfilled' THEN
                    identity_verified_by IS NOT NULL AND identity_verified_at IS NOT NULL AND verification_method IS NOT NULL
                    AND fulfilment_evidence_ref IS NOT NULL AND length(btrim(fulfilment_evidence_ref)) > 0
                    AND fulfilment_scope_json IS NOT NULL
                    AND legal_hold_blocked = FALSE
                    AND reason_code IS DISTINCT FROM 'LEGAL_HOLD_ACTIVE'
                  WHEN closed_outcome = 'partially_fulfilled' THEN
                    identity_verified_by IS NOT NULL AND identity_verified_at IS NOT NULL AND verification_method IS NOT NULL
                    AND fulfilment_evidence_ref IS NOT NULL AND length(btrim(fulfilment_evidence_ref)) > 0
                    AND fulfilment_scope_json IS NOT NULL
                    AND outcome_reason IS NOT NULL AND length(btrim(outcome_reason)) > 0
                    AND (CASE WHEN legal_hold_blocked = TRUE
                              THEN (kind = 'erasure' AND reason_code = 'LEGAL_HOLD_ACTIVE')
                              ELSE (reason_code IS DISTINCT FROM 'LEGAL_HOLD_ACTIVE') END)
                  WHEN closed_outcome = 'rejected' THEN
                    reason_code IS NOT NULL
                    AND outcome_reason IS NOT NULL AND length(btrim(outcome_reason)) > 0
                    AND (CASE WHEN reason_code = 'LEGAL_HOLD_ACTIVE'
                              THEN (kind = 'erasure' AND legal_hold_blocked = TRUE)
                              ELSE legal_hold_blocked = FALSE END)
                  ELSE FALSE
                END
              ELSE FALSE
            END
            """,
            name="ck_privacy_request_lifecycle",
        ),
    )
    op.create_index(
        "ix_privacy_request_status_kind_due",
        "privacy_request",
        ["tenant_id", "status", "kind", "due_at"],
    )

    # 6. privacy_request_event (append-only)
    op.create_table(
        "privacy_request_event",
        _pk(),
        _tenant(),
        sa.Column("request_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("from_status", sa.String(30), nullable=True),
        sa.Column("to_status", sa.String(30), nullable=False),
        sa.Column("actor_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("actor_kind", sa.String(20), nullable=False),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("reason_code", sa.String(60), nullable=True),
        sa.Column("reason", sa.Text, nullable=True),
        sa.Column("evidence_ref", sa.String(500), nullable=True),
        sa.Column("metadata_json", pg.JSONB, nullable=False),
        _ts("occurred_at", nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "request_id"],
            ["privacy_request.tenant_id", "privacy_request.id"],
            name="fk_privacy_request_event_req_tenant",
            ondelete="RESTRICT",
        ),
    )
    op.create_index(
        "ix_privacy_request_event_req_time",
        "privacy_request_event",
        ["tenant_id", "request_id", "occurred_at"],
    )
    op.execute(
        """
        CREATE FUNCTION prevent_privacy_request_event_mutation() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'privacy_request_event is append-only';
        END;
        $$ LANGUAGE plpgsql;
        CREATE TRIGGER trg_privacy_request_event_immutable
            BEFORE UPDATE OR DELETE ON privacy_request_event
            FOR EACH ROW EXECUTE FUNCTION prevent_privacy_request_event_mutation();
        """
    )

    # 7. deletion_assessment
    op.create_table(
        "deletion_assessment",
        _pk(),
        _tenant(),
        sa.Column("privacy_request_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("retention_rule_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("scope_module", sa.String(40), nullable=False),
        sa.Column("subject_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("subject_ref", sa.String(200), nullable=False),
        _ts("retention_start_at", nullable=True),
        _ts("retention_expires_at", nullable=True),
        sa.Column("dry_run", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("hold_blocked", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("blocking_hold_ids", pg.JSONB, nullable=False),
        sa.Column("conflict_rule_ids", pg.JSONB, nullable=False),
        sa.Column(
            "stale_reevaluation_required",
            sa.Boolean,
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("idempotency_key", sa.String(120), nullable=True),
        sa.Column("status", sa.String(40), nullable=False),
        sa.Column("summary_json", pg.JSONB, nullable=False),
        _ts("assessed_at", nullable=False),
        sa.Column("created_by", pg.UUID(as_uuid=True), nullable=False),
        _ts("created_at", nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "privacy_request_id"],
            ["privacy_request.tenant_id", "privacy_request.id"],
            name="fk_deletion_assessment_request_tenant",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "retention_rule_id"],
            ["retention_rule.tenant_id", "retention_rule.id"],
            name="fk_deletion_assessment_rule_tenant",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "idempotency_key",
            name="uq_deletion_assessment_tenant_idempotency",
        ),
        sa.CheckConstraint("dry_run = TRUE", name="ck_deletion_assessment_dry_run"),
        sa.CheckConstraint(
            "scope_module IN ('vendors', 'contracts', 'forms', 'documents', 'all')",
            name="ck_deletion_assessment_scope_module",
        ),
        sa.CheckConstraint(
            "status IN ('planned', 'dry_run_completed', 'blocked_by_hold', "
            "'conflict_manual_review', 'stale', 'awaiting_owner_consumer')",
            name="ck_deletion_assessment_status",
        ),
    )
    op.create_index(
        "ix_deletion_assessment_status_scope",
        "deletion_assessment",
        ["tenant_id", "status", "scope_module", "stale_reevaluation_required"],
    )
    op.create_index(
        "ix_deletion_assessment_request",
        "deletion_assessment",
        ["tenant_id", "privacy_request_id"],
    )
    op.create_index(
        "ix_deletion_assessment_rule",
        "deletion_assessment",
        ["tenant_id", "retention_rule_id"],
    )

    # 8. compliance_control
    op.create_table(
        "compliance_control",
        _pk(),
        _tenant(),
        sa.Column("control_code", sa.String(80), nullable=False),
        sa.Column("framework", sa.String(80), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("description", sa.Text, nullable=False),
        sa.Column("owner_user_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("created_by", pg.UUID(as_uuid=True), nullable=False),
        _ts("created_at", nullable=False),
        _ts("updated_at", nullable=False),
        sa.UniqueConstraint("tenant_id", "id", name="uq_compliance_control_tenant_id"),
        sa.UniqueConstraint("tenant_id", "control_code", name="uq_compliance_control_tenant_code"),
        sa.CheckConstraint(
            "status IN ('not_started', 'in_progress', 'implemented', 'needs_review')",
            name="ck_compliance_control_status",
        ),
    )
    op.create_index(
        "ix_compliance_control_framework_status",
        "compliance_control",
        ["tenant_id", "framework", "status"],
    )

    # 9. evidence_item
    op.create_table(
        "evidence_item",
        _pk(),
        _tenant(),
        sa.Column("control_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("privacy_request_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("evidence_type", sa.String(30), nullable=False),
        sa.Column("storage_key", sa.String(500), nullable=True),
        sa.Column("file_name", sa.String(255), nullable=True),
        sa.Column("media_type", sa.String(120), nullable=True),
        sa.Column("byte_size", sa.BigInteger, nullable=True),
        sa.Column("sha256", sa.String(64), nullable=True),
        sa.Column("scan_status", sa.String(30), nullable=False),
        sa.Column("scan_detail", sa.String(500), nullable=True),
        sa.Column("external_ref", sa.String(500), nullable=True),
        sa.Column("valid_until", sa.Date, nullable=True),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("collected_by", pg.UUID(as_uuid=True), nullable=False),
        _ts("collected_at", nullable=False),
        sa.Column("verified_by", pg.UUID(as_uuid=True), nullable=True),
        _ts("verified_at", nullable=True),
        sa.Column("verification_notes", sa.Text, nullable=True),
        _ts("created_at", nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "control_id"],
            ["compliance_control.tenant_id", "compliance_control.id"],
            name="fk_evidence_item_control_tenant",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "privacy_request_id"],
            ["privacy_request.tenant_id", "privacy_request.id"],
            name="fk_evidence_item_request_tenant",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("tenant_id", "id", name="uq_evidence_item_tenant_id"),
        sa.CheckConstraint(
            "control_id IS NOT NULL OR privacy_request_id IS NOT NULL",
            name="ck_evidence_item_association",
        ),
        sa.CheckConstraint(
            "evidence_type IN ('uploaded_file', 'external_reference', 'system_attestation')",
            name="ck_evidence_item_type",
        ),
        sa.CheckConstraint(
            "scan_status IN ('pending', 'clean', 'quarantined', 'rejected', 'not_applicable')",
            name="ck_evidence_item_scan_status",
        ),
        sa.CheckConstraint(
            "byte_size IS NULL OR byte_size >= 0",
            name="ck_evidence_item_byte_size",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'collected', 'verified', 'expired', 'retired')",
            name="ck_evidence_item_status",
        ),
        sa.CheckConstraint(
            "(evidence_type = 'uploaded_file' AND storage_key IS NOT NULL AND file_name IS NOT NULL "
            "AND media_type IS NOT NULL AND byte_size IS NOT NULL AND sha256 IS NOT NULL "
            "AND external_ref IS NULL AND scan_status IN ('pending', 'clean', 'quarantined', 'rejected')) "
            "OR (evidence_type = 'external_reference' AND external_ref IS NOT NULL AND storage_key IS NULL "
            "AND file_name IS NULL AND media_type IS NULL AND byte_size IS NULL AND sha256 IS NULL "
            "AND scan_status = 'not_applicable') "
            "OR (evidence_type = 'system_attestation' AND storage_key IS NULL AND file_name IS NULL "
            "AND media_type IS NULL AND byte_size IS NULL AND sha256 IS NULL AND external_ref IS NULL "
            "AND scan_status = 'not_applicable')",
            name="ck_evidence_item_type_shape",
        ),
        sa.CheckConstraint(
            "(status = 'verified' AND verified_by IS NOT NULL AND verified_at IS NOT NULL "
            "AND (evidence_type <> 'uploaded_file' OR scan_status = 'clean')) "
            "OR (status IN ('draft', 'collected') AND verified_by IS NULL AND verified_at IS NULL) "
            "OR (status IN ('expired', 'retired'))",
            name="ck_evidence_item_verification_gate",
        ),
    )
    op.create_index(
        "ix_evidence_item_control_status_scan",
        "evidence_item",
        ["tenant_id", "control_id", "status", "scan_status"],
    )
    op.create_index(
        "ix_evidence_item_request_status_scan",
        "evidence_item",
        ["tenant_id", "privacy_request_id", "status", "scan_status"],
    )

    # 10. Forced RLS on all 9 tenant-owned tables
    for table in ALL_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} "
            f"USING (tenant_id = {TENANT_CTX}) WITH CHECK (tenant_id = {TENANT_CTX})"
        )

    # 11. Least-privilege grants to runtime role (no DELETE on mutable tables)
    for table in MUTABLE_TABLES:
        op.execute(f"GRANT SELECT, INSERT, UPDATE ON {table} TO {APP_ROLE}")
    for table in APPEND_ONLY_TABLES:
        op.execute(f"GRANT SELECT, INSERT ON {table} TO {APP_ROLE}")

    # 12. Permission seeding with fail-fast ownership safeguard
    bind = op.get_bind()
    existing_perms = list(
        bind.execute(
            sa.text("SELECT key FROM permission WHERE key = ANY(:keys)").bindparams(
                keys=list(NEW_PERM_KEYS)
            )
        ).scalars()
    )
    if existing_perms:
        raise RuntimeError(
            f"Migration 0008 cannot own pre-existing permissions: {sorted(existing_perms)}"
        )

    existing_mappings = list(
        bind.execute(
            sa.text(
                "SELECT r.key || ':' || rp.permission_key "
                "FROM role_permission rp "
                "JOIN role r ON r.id = rp.role_id "
                "WHERE r.tenant_id IS NULL AND rp.permission_key = ANY(:keys)"
            ).bindparams(keys=list(NEW_PERM_KEYS))
        ).scalars()
    )
    if existing_mappings:
        raise RuntimeError(
            f"Migration 0008 cannot own pre-existing role_permission rows: {sorted(existing_mappings)}"
        )

    for perm_key, perm_desc in NEW_PERMISSIONS:
        op.execute(
            sa.text("INSERT INTO permission (key, description) VALUES (:k, :d)").bindparams(
                k=perm_key, d=perm_desc
            )
        )

    for role_key, perm_keys in ROLE_PERM_ADDS:
        for perm_key in perm_keys:
            op.execute(
                sa.text(
                    "INSERT INTO role_permission (role_id, permission_key) "
                    "SELECT id, :p FROM role WHERE key = :r AND tenant_id IS NULL"
                ).bindparams(r=role_key, p=perm_key)
            )


def downgrade() -> None:
    op.execute(
        sa.text(
            "DELETE FROM role_permission "
            "WHERE permission_key = ANY(:keys) "
            "AND role_id IN (SELECT id FROM role WHERE tenant_id IS NULL)"
        ).bindparams(keys=list(NEW_PERM_KEYS))
    )
    op.execute(
        sa.text("DELETE FROM permission WHERE key = ANY(:keys)").bindparams(
            keys=list(NEW_PERM_KEYS)
        )
    )

    op.execute(
        "DROP TRIGGER IF EXISTS trg_privacy_request_event_immutable ON privacy_request_event"
    )
    op.execute("DROP FUNCTION IF EXISTS prevent_privacy_request_event_mutation()")
    op.execute("DROP TRIGGER IF EXISTS trg_legal_hold_event_immutable ON legal_hold_event")
    op.execute("DROP FUNCTION IF EXISTS prevent_legal_hold_event_mutation()")

    op.drop_index("uq_retention_rule_active_key", table_name="retention_rule")
    for table in reversed(ALL_TABLES):
        op.drop_table(table)
