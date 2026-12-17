"""SQLAlchemy ORM models for Privacy & Compliance mapped 1:1 to Migration 0008."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from trust.shared.db import Base


def _pk() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )


def _tenant() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenant.id", ondelete="RESTRICT"),
        nullable=False,
    )


class RetentionRule(Base):
    __tablename__ = "retention_rule"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_retention_rule_tenant_id"),
        UniqueConstraint(
            "tenant_id", "rule_key", "version", name="uq_retention_rule_tenant_key_version"
        ),
        CheckConstraint("version >= 1", name="version"),
        CheckConstraint("retention_days > 0", name="days"),
        CheckConstraint("priority >= 0", name="priority"),
        CheckConstraint(
            "module_scope IN ('vendors', 'contracts', 'forms', 'documents', 'all')",
            name="module_scope",
        ),
        CheckConstraint(
            "(module_scope = 'vendors' AND anchor_event IN ('vendor_decided', 'vendor_offboarded')) "
            "OR (module_scope = 'contracts' AND anchor_event IN ('contract_terminated', 'contract_expired')) "
            "OR (module_scope = 'forms' AND anchor_event IN ('submission_submitted', 'submission_decided')) "
            "OR (module_scope = 'documents' AND anchor_event IN ('extraction_deactivated')) "
            "OR (module_scope = 'all' AND anchor_event IN ('owner_adapter_lifecycle'))",
            name="anchor_event",
        ),
        CheckConstraint("action IN ('archive', 'anonymize', 'delete')", name="action"),
        CheckConstraint(
            "status IN ('draft', 'active', 'superseded', 'retired')",
            name="status",
        ),
        CheckConstraint(
            "effective_to IS NULL OR effective_to > effective_from",
            name="effective_window",
        ),
        Index(
            "ix_retention_rule_scope_class_status",
            "tenant_id",
            "module_scope",
            "data_class",
            "status",
        ),
        Index(
            "uq_retention_rule_active_key",
            "tenant_id",
            "rule_key",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
    )

    id: Mapped[uuid.UUID] = _pk()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    rule_key: Mapped[str] = mapped_column(String(80), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    module_scope: Mapped[str] = mapped_column(String(40), nullable=False)
    data_class: Mapped[str] = mapped_column(String(40), nullable=False)
    anchor_event: Mapped[str] = mapped_column(String(60), nullable=False)
    retention_days: Mapped[int] = mapped_column(Integer, nullable=False)
    action: Mapped[str] = mapped_column(String(20), nullable=False)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, server_default="100")
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    effective_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ProcessingRecord(Base):
    __tablename__ = "processing_record"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "retention_rule_id"],
            ["retention_rule.tenant_id", "retention_rule.id"],
            name="fk_processing_record_retention_rule_tenant",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("tenant_id", "id", name="uq_processing_record_tenant_id"),
        UniqueConstraint("tenant_id", "record_key", name="uq_processing_record_tenant_key"),
        CheckConstraint(
            "lawful_basis IN ('consent', 'contract', 'legal_obligation', "
            "'vital_interests', 'public_task', 'legitimate_interests')",
            name="lawful_basis",
        ),
        CheckConstraint(
            "data_classification IN ('public', 'internal', 'confidential', 'restricted')",
            name="classification",
        ),
        CheckConstraint(
            "status IN ('draft', 'active', 'retired')",
            name="status",
        ),
        Index(
            "ix_processing_record_status_class",
            "tenant_id",
            "status",
            "data_classification",
        ),
        Index("ix_processing_record_retention_rule", "tenant_id", "retention_rule_id"),
    )

    id: Mapped[uuid.UUID] = _pk()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    record_key: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    lawful_basis: Mapped[str] = mapped_column(String(40), nullable=False)
    lawful_basis_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    consent_mechanism: Mapped[str | None] = mapped_column(String(200), nullable=True)
    data_categories: Mapped[Any] = mapped_column(JSONB, nullable=False)
    data_subjects: Mapped[Any] = mapped_column(JSONB, nullable=False)
    data_classification: Mapped[str] = mapped_column(String(20), nullable=False)
    owner_department: Mapped[str] = mapped_column(String(120), nullable=False)
    cloud_ai_eligible: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    cross_border_transfer: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    transfer_safeguards: Mapped[str | None] = mapped_column(Text, nullable=True)
    retention_rule_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LegalHold(Base):
    __tablename__ = "legal_hold"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_legal_hold_tenant_id"),
        UniqueConstraint("tenant_id", "hold_code", name="uq_legal_hold_tenant_code"),
        CheckConstraint(
            "scope_module IN ('vendors', 'contracts', 'forms', 'documents', 'all')",
            name="scope_module",
        ),
        CheckConstraint(
            "(scope_subject_id IS NULL AND scope_subject_ref IS NULL) "
            "OR (scope_subject_id IS NOT NULL AND scope_subject_ref IS NULL AND scope_module <> 'all') "
            "OR (scope_subject_id IS NULL AND scope_subject_ref IS NOT NULL AND length(btrim(scope_subject_ref)) > 0)",
            name="subject_scope",
        ),
        CheckConstraint("status IN ('active', 'released')", name="status"),
        CheckConstraint(
            "(status = 'active' AND released_by IS NULL AND released_at IS NULL AND release_reason IS NULL) "
            "OR (status = 'released' AND released_by IS NOT NULL AND released_at IS NOT NULL "
            "AND release_reason IS NOT NULL AND length(btrim(release_reason)) > 0)",
            name="release_fields",
        ),
        Index(
            "ix_legal_hold_active_scope",
            "tenant_id",
            "status",
            "scope_module",
            "scope_subject_id",
        ),
    )

    id: Mapped[uuid.UUID] = _pk()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    hold_code: Mapped[str] = mapped_column(String(80), nullable=False)
    scope_module: Mapped[str] = mapped_column(String(40), nullable=False)
    scope_subject_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    scope_subject_ref: Mapped[str | None] = mapped_column(String(200), nullable=True)
    reason_code: Mapped[str] = mapped_column(String(60), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    placed_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    placed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    released_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    release_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class LegalHoldEvent(Base):
    """Append-only legal hold event log (immutable via DB trigger)."""

    __tablename__ = "legal_hold_event"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "hold_id"],
            ["legal_hold.tenant_id", "legal_hold.id"],
            name="fk_legal_hold_event_hold_tenant",
            ondelete="RESTRICT",
        ),
        CheckConstraint("event_type IN ('placed', 'released')", name="type"),
        Index("ix_legal_hold_event_hold_time", "tenant_id", "hold_id", "occurred_at"),
    )

    id: Mapped[uuid.UUID] = _pk()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    hold_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    event_type: Mapped[str] = mapped_column(String(30), nullable=False)
    actor_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    actor_kind: Mapped[str] = mapped_column(String(20), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(60), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    scope_snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PrivacyRequest(Base):
    __tablename__ = "privacy_request"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_privacy_request_tenant_id"),
        UniqueConstraint("tenant_id", "request_number", name="uq_privacy_request_tenant_number"),
        CheckConstraint(
            "kind IN ('access', 'erasure', 'rectification', 'portability', 'restriction')",
            name="kind",
        ),
        CheckConstraint(
            "status IN ('received', 'identity_verified', 'in_progress', "
            "'fulfilled', 'partially_fulfilled', 'rejected', 'closed')",
            name="status",
        ),
        CheckConstraint(
            "reason_code IS NULL OR reason_code IN ("
            "'IDENTITY_UNVERIFIED', 'DUPLICATE_REQUEST', 'EXEMPT_STATUTORY', "
            "'LEGAL_HOLD_ACTIVE', 'EXCESSIVE_OR_UNFOUNDED', 'SUBJECT_NOT_FOUND', 'REQUEST_WITHDRAWN')",
            name="reason_code",
        ),
        CheckConstraint(
            "closed_outcome IS NULL OR closed_outcome IN ('fulfilled', 'partially_fulfilled', 'rejected')",
            name="closed_outcome",
        ),
        CheckConstraint(
            """
            CASE
              WHEN jsonb_typeof(blocking_hold_ids) <> 'array' THEN FALSE
              WHEN legal_hold_blocked = FALSE AND jsonb_array_length(blocking_hold_ids) = 0 THEN TRUE
              WHEN legal_hold_blocked = TRUE AND kind = 'erasure' AND jsonb_array_length(blocking_hold_ids) > 0 THEN TRUE
              ELSE FALSE
            END
            """,
            name="hold_blocking",
        ),
        CheckConstraint(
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
            name="fulfilment_scope",
        ),
        CheckConstraint(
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
            name="lifecycle",
        ),
        Index(
            "ix_privacy_request_status_kind_due",
            "tenant_id",
            "status",
            "kind",
            "due_at",
        ),
    )

    id: Mapped[uuid.UUID] = _pk()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    request_number: Mapped[str] = mapped_column(String(80), nullable=False)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    subject_ref: Mapped[str] = mapped_column(String(200), nullable=False)
    subject_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    requester_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    identity_verified_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    identity_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    verification_method: Mapped[str | None] = mapped_column(String(60), nullable=True)
    verification_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    legal_hold_blocked: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    blocking_hold_ids: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    fulfilment_scope_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    fulfilment_evidence_ref: Mapped[str | None] = mapped_column(String(500), nullable=True)
    reason_code: Mapped[str | None] = mapped_column(String(60), nullable=True)
    outcome_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    closed_outcome: Mapped[str | None] = mapped_column(String(30), nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PrivacyRequestEvent(Base):
    """Append-only DSAR event log (immutable via DB trigger)."""

    __tablename__ = "privacy_request_event"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "request_id"],
            ["privacy_request.tenant_id", "privacy_request.id"],
            name="fk_privacy_request_event_req_tenant",
            ondelete="RESTRICT",
        ),
        Index("ix_privacy_request_event_req_time", "tenant_id", "request_id", "occurred_at"),
    )

    id: Mapped[uuid.UUID] = _pk()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    request_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    to_status: Mapped[str] = mapped_column(String(30), nullable=False)
    actor_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    actor_kind: Mapped[str] = mapped_column(String(20), nullable=False)
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    reason_code: Mapped[str | None] = mapped_column(String(60), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_ref: Mapped[str | None] = mapped_column(String(500), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class DeletionAssessment(Base):
    __tablename__ = "deletion_assessment"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "privacy_request_id"],
            ["privacy_request.tenant_id", "privacy_request.id"],
            name="fk_deletion_assessment_request_tenant",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "retention_rule_id"],
            ["retention_rule.tenant_id", "retention_rule.id"],
            name="fk_deletion_assessment_rule_tenant",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "tenant_id",
            "idempotency_key",
            name="uq_deletion_assessment_tenant_idempotency",
        ),
        CheckConstraint("dry_run = TRUE", name="dry_run"),
        CheckConstraint(
            "scope_module IN ('vendors', 'contracts', 'forms', 'documents', 'all')",
            name="scope_module",
        ),
        CheckConstraint(
            "status IN ('planned', 'dry_run_completed', 'blocked_by_hold', "
            "'conflict_manual_review', 'stale', 'awaiting_owner_consumer')",
            name="status",
        ),
        Index(
            "ix_deletion_assessment_status_scope",
            "tenant_id",
            "status",
            "scope_module",
            "stale_reevaluation_required",
        ),
        Index("ix_deletion_assessment_request", "tenant_id", "privacy_request_id"),
        Index("ix_deletion_assessment_rule", "tenant_id", "retention_rule_id"),
    )

    id: Mapped[uuid.UUID] = _pk()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    privacy_request_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    retention_rule_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    scope_module: Mapped[str] = mapped_column(String(40), nullable=False)
    subject_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    subject_ref: Mapped[str] = mapped_column(String(200), nullable=False)
    retention_start_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    retention_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    dry_run: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    hold_blocked: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    blocking_hold_ids: Mapped[list[Any]] = mapped_column(JSONB, nullable=False)
    conflict_rule_ids: Mapped[list[Any]] = mapped_column(JSONB, nullable=False)
    stale_reevaluation_required: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(40), nullable=False)
    summary_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    assessed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ComplianceControl(Base):
    __tablename__ = "compliance_control"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_compliance_control_tenant_id"),
        UniqueConstraint("tenant_id", "control_code", name="uq_compliance_control_tenant_code"),
        CheckConstraint(
            "status IN ('not_started', 'in_progress', 'implemented', 'needs_review')",
            name="status",
        ),
        Index("ix_compliance_control_framework_status", "tenant_id", "framework", "status"),
    )

    id: Mapped[uuid.UUID] = _pk()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    control_code: Mapped[str] = mapped_column(String(80), nullable=False)
    framework: Mapped[str] = mapped_column(String(80), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class EvidenceItem(Base):
    __tablename__ = "evidence_item"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "control_id"],
            ["compliance_control.tenant_id", "compliance_control.id"],
            name="fk_evidence_item_control_tenant",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "privacy_request_id"],
            ["privacy_request.tenant_id", "privacy_request.id"],
            name="fk_evidence_item_request_tenant",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("tenant_id", "id", name="uq_evidence_item_tenant_id"),
        CheckConstraint(
            "control_id IS NOT NULL OR privacy_request_id IS NOT NULL",
            name="association",
        ),
        CheckConstraint(
            "evidence_type IN ('uploaded_file', 'external_reference', 'system_attestation')",
            name="type",
        ),
        CheckConstraint(
            "scan_status IN ('pending', 'clean', 'quarantined', 'rejected', 'not_applicable')",
            name="scan_status",
        ),
        CheckConstraint("byte_size IS NULL OR byte_size >= 0", name="byte_size"),
        CheckConstraint(
            "status IN ('draft', 'collected', 'verified', 'expired', 'retired')",
            name="status",
        ),
        CheckConstraint(
            "(evidence_type = 'uploaded_file' AND storage_key IS NOT NULL AND file_name IS NOT NULL "
            "AND media_type IS NOT NULL AND byte_size IS NOT NULL AND sha256 IS NOT NULL "
            "AND external_ref IS NULL AND scan_status IN ('pending', 'clean', 'quarantined', 'rejected')) "
            "OR (evidence_type = 'external_reference' AND external_ref IS NOT NULL AND storage_key IS NULL "
            "AND file_name IS NULL AND media_type IS NULL AND byte_size IS NULL AND sha256 IS NULL "
            "AND scan_status = 'not_applicable') "
            "OR (evidence_type = 'system_attestation' AND storage_key IS NULL AND file_name IS NULL "
            "AND media_type IS NULL AND byte_size IS NULL AND sha256 IS NULL AND external_ref IS NULL "
            "AND scan_status = 'not_applicable')",
            name="type_shape",
        ),
        CheckConstraint(
            "(status = 'verified' AND verified_by IS NOT NULL AND verified_at IS NOT NULL "
            "AND (evidence_type <> 'uploaded_file' OR scan_status = 'clean')) "
            "OR (status IN ('draft', 'collected') AND verified_by IS NULL AND verified_at IS NULL) "
            "OR (status IN ('expired', 'retired'))",
            name="verification_gate",
        ),
        Index(
            "ix_evidence_item_control_status_scan",
            "tenant_id",
            "control_id",
            "status",
            "scan_status",
        ),
        Index(
            "ix_evidence_item_request_status_scan",
            "tenant_id",
            "privacy_request_id",
            "status",
            "scan_status",
        ),
    )

    id: Mapped[uuid.UUID] = _pk()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    control_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    privacy_request_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    evidence_type: Mapped[str] = mapped_column(String(30), nullable=False)
    storage_key: Mapped[str | None] = mapped_column(String(500), nullable=True)
    file_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    media_type: Mapped[str | None] = mapped_column(String(120), nullable=True)
    byte_size: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    scan_status: Mapped[str] = mapped_column(String(30), nullable=False)
    scan_detail: Mapped[str | None] = mapped_column(String(500), nullable=True)
    external_ref: Mapped[str | None] = mapped_column(String(500), nullable=True)
    valid_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    collected_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    verified_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verification_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ComplianceReport(Base):
    __tablename__ = "compliance_report"

    id: Mapped[uuid.UUID] = _pk()
    tenant_id: Mapped[uuid.UUID] = _tenant()
    framework: Mapped[str] = mapped_column(String(32), nullable=False)
    framework_version: Mapped[str] = mapped_column(String(32), nullable=False)
    report_format: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="generating")
    filters_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    date_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    date_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    content_bytes: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    content_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    generated_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    download_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
