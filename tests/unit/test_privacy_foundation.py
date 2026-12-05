"""Unit tests for Step 19 Checkpoint 4.2.2 foundational Privacy & Compliance components."""

from __future__ import annotations

import uuid
from dataclasses import is_dataclass
from typing import Any

import pytest
import trust.platform.tenancy.models  # noqa: F401
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from trust.modules.privacy_compliance.errors import (
    OwnerAdapterNotConfigured,
    RetentionAnchorUnavailable,
    RetentionRuleEffectiveWindowConflict,
    ServiceUnavailable,
)
from trust.modules.privacy_compliance.events import (
    OUTBOX_PAYLOAD_SCHEMAS,
    PRIVACY_LEGAL_HOLD_PLACED,
    PRIVACY_LEGAL_HOLD_RELEASED,
    PRIVACY_REQUEST_FULFILLED,
    PRIVACY_REQUEST_RECEIVED,
    PRIVACY_REQUEST_REJECTED,
    PRIVACY_REQUEST_VERIFIED,
    RETENTION_DELETION_PLANNED,
    RETENTION_RULE_ACTIVATED,
    deletion_planned_payload,
    emit_privacy_event,
    legal_hold_placed_payload,
    legal_hold_released_payload,
    request_fulfilled_payload,
    request_received_payload,
    request_rejected_payload,
    request_verified_payload,
    retention_rule_activated_payload,
    validate_audit_metadata,
    validate_outbox_payload,
)
from trust.modules.privacy_compliance.models import (
    ComplianceControl,
    DeletionAssessment,
    EvidenceItem,
    LegalHold,
    LegalHoldEvent,
    PrivacyRequest,
    PrivacyRequestEvent,
    ProcessingRecord,
    RetentionRule,
)
from trust.platform.audit.models import AuditEvent
from trust.shared.db import Base
from trust.shared.errors import ValidationFailed
from trust.shared.outbox import OutboxEvent
from trust.shared.privacy_ports import (
    DELETION_ASSESSMENT_STATUSES,
    OWNER_MODULES,
    DeletionExecutionResult,
    DeletionPlanResult,
    LegalHoldStatus,
    RetentionCandidateRef,
    RetentionEligibilityAssessment,
    canonical_privacy_lock_key,
    parse_subject_ref,
)

# Exact Migration 0008 column specs: (type_cls, nullable, has_server_default)
EXPECTED_SCHEMA: dict[str, dict[str, tuple[type[Any], bool, bool]]] = {
    "retention_rule": {
        "id": (UUID, False, True),
        "tenant_id": (UUID, False, False),
        "rule_key": (String, False, False),
        "version": (Integer, False, False),
        "module_scope": (String, False, False),
        "data_class": (String, False, False),
        "anchor_event": (String, False, False),
        "retention_days": (Integer, False, False),
        "action": (String, False, False),
        "priority": (Integer, False, True),
        "effective_from": (DateTime, False, False),
        "effective_to": (DateTime, True, False),
        "status": (String, False, False),
        "created_by": (UUID, False, False),
        "created_at": (DateTime, False, False),
    },
    "processing_record": {
        "id": (UUID, False, True),
        "tenant_id": (UUID, False, False),
        "record_key": (String, False, False),
        "name": (String, False, False),
        "purpose": (Text, False, False),
        "lawful_basis": (String, False, False),
        "lawful_basis_notes": (Text, True, False),
        "consent_mechanism": (String, True, False),
        "data_categories": (JSONB, False, False),
        "data_subjects": (JSONB, False, False),
        "data_classification": (String, False, False),
        "owner_department": (String, False, False),
        "cloud_ai_eligible": (Boolean, False, True),
        "cross_border_transfer": (Boolean, False, True),
        "transfer_safeguards": (Text, True, False),
        "retention_rule_id": (UUID, True, False),
        "status": (String, False, False),
        "created_by": (UUID, False, False),
        "created_at": (DateTime, False, False),
        "updated_at": (DateTime, False, False),
    },
    "legal_hold": {
        "id": (UUID, False, True),
        "tenant_id": (UUID, False, False),
        "hold_code": (String, False, False),
        "scope_module": (String, False, False),
        "scope_subject_id": (UUID, True, False),
        "scope_subject_ref": (String, True, False),
        "reason_code": (String, False, False),
        "reason": (Text, False, False),
        "status": (String, False, False),
        "placed_by": (UUID, False, False),
        "placed_at": (DateTime, False, False),
        "released_by": (UUID, True, False),
        "released_at": (DateTime, True, False),
        "release_reason": (Text, True, False),
    },
    "legal_hold_event": {
        "id": (UUID, False, True),
        "tenant_id": (UUID, False, False),
        "hold_id": (UUID, False, False),
        "event_type": (String, False, False),
        "actor_id": (UUID, False, False),
        "actor_kind": (String, False, False),
        "reason_code": (String, False, False),
        "notes": (Text, True, False),
        "scope_snapshot_json": (JSONB, False, False),
        "occurred_at": (DateTime, False, False),
    },
    "privacy_request": {
        "id": (UUID, False, True),
        "tenant_id": (UUID, False, False),
        "request_number": (String, False, False),
        "kind": (String, False, False),
        "subject_ref": (String, False, False),
        "subject_email": (String, True, False),
        "requester_name": (String, True, False),
        "status": (String, False, False),
        "identity_verified_by": (UUID, True, False),
        "identity_verified_at": (DateTime, True, False),
        "verification_method": (String, True, False),
        "verification_notes": (Text, True, False),
        "due_at": (DateTime, True, False),
        "legal_hold_blocked": (Boolean, False, True),
        "blocking_hold_ids": (JSONB, False, True),
        "fulfilment_scope_json": (JSONB, True, False),
        "fulfilment_evidence_ref": (String, True, False),
        "reason_code": (String, True, False),
        "outcome_reason": (Text, True, False),
        "closed_outcome": (String, True, False),
        "created_by": (UUID, False, False),
        "created_at": (DateTime, False, False),
        "updated_at": (DateTime, False, False),
        "closed_at": (DateTime, True, False),
    },
    "privacy_request_event": {
        "id": (UUID, False, True),
        "tenant_id": (UUID, False, False),
        "request_id": (UUID, False, False),
        "from_status": (String, True, False),
        "to_status": (String, False, False),
        "actor_id": (UUID, False, False),
        "actor_kind": (String, False, False),
        "action": (String, False, False),
        "reason_code": (String, True, False),
        "reason": (Text, True, False),
        "evidence_ref": (String, True, False),
        "metadata_json": (JSONB, False, False),
        "occurred_at": (DateTime, False, False),
    },
    "deletion_assessment": {
        "id": (UUID, False, True),
        "tenant_id": (UUID, False, False),
        "privacy_request_id": (UUID, True, False),
        "retention_rule_id": (UUID, True, False),
        "scope_module": (String, False, False),
        "subject_id": (UUID, True, False),
        "subject_ref": (String, False, False),
        "retention_start_at": (DateTime, True, False),
        "retention_expires_at": (DateTime, True, False),
        "dry_run": (Boolean, False, True),
        "hold_blocked": (Boolean, False, True),
        "blocking_hold_ids": (JSONB, False, False),
        "conflict_rule_ids": (JSONB, False, False),
        "stale_reevaluation_required": (Boolean, False, True),
        "idempotency_key": (String, True, False),
        "status": (String, False, False),
        "summary_json": (JSONB, False, False),
        "assessed_at": (DateTime, False, False),
        "created_by": (UUID, False, False),
        "created_at": (DateTime, False, False),
    },
    "compliance_control": {
        "id": (UUID, False, True),
        "tenant_id": (UUID, False, False),
        "control_code": (String, False, False),
        "framework": (String, False, False),
        "title": (String, False, False),
        "description": (Text, False, False),
        "owner_user_id": (UUID, True, False),
        "status": (String, False, False),
        "created_by": (UUID, False, False),
        "created_at": (DateTime, False, False),
        "updated_at": (DateTime, False, False),
    },
    "evidence_item": {
        "id": (UUID, False, True),
        "tenant_id": (UUID, False, False),
        "control_id": (UUID, True, False),
        "privacy_request_id": (UUID, True, False),
        "title": (String, False, False),
        "evidence_type": (String, False, False),
        "storage_key": (String, True, False),
        "file_name": (String, True, False),
        "media_type": (String, True, False),
        "byte_size": (BigInteger, True, False),
        "sha256": (String, True, False),
        "scan_status": (String, False, False),
        "scan_detail": (String, True, False),
        "external_ref": (String, True, False),
        "valid_until": (Date, True, False),
        "status": (String, False, False),
        "collected_by": (UUID, False, False),
        "collected_at": (DateTime, False, False),
        "verified_by": (UUID, True, False),
        "verified_at": (DateTime, True, False),
        "verification_notes": (Text, True, False),
        "created_at": (DateTime, False, False),
    },
}

EXPECTED_UNIQUE_CONSTRAINTS: dict[str, set[str]] = {
    "retention_rule": {
        "uq_retention_rule_tenant_id",
        "uq_retention_rule_tenant_key_version",
    },
    "processing_record": {
        "uq_processing_record_tenant_id",
        "uq_processing_record_tenant_key",
    },
    "legal_hold": {"uq_legal_hold_tenant_id", "uq_legal_hold_tenant_code"},
    "legal_hold_event": set(),
    "privacy_request": {
        "uq_privacy_request_tenant_id",
        "uq_privacy_request_tenant_number",
    },
    "privacy_request_event": set(),
    "deletion_assessment": {"uq_deletion_assessment_tenant_idempotency"},
    "compliance_control": {
        "uq_compliance_control_tenant_id",
        "uq_compliance_control_tenant_code",
    },
    "evidence_item": {"uq_evidence_item_tenant_id"},
}

EXPECTED_COMPOSITE_FKS: dict[str, dict[str, tuple[list[str], str, list[str]]]] = {
    "retention_rule": {},
    "processing_record": {
        "fk_processing_record_retention_rule_tenant": (
            ["tenant_id", "retention_rule_id"],
            "retention_rule",
            ["tenant_id", "id"],
        )
    },
    "legal_hold": {},
    "legal_hold_event": {
        "fk_legal_hold_event_hold_tenant": (
            ["tenant_id", "hold_id"],
            "legal_hold",
            ["tenant_id", "id"],
        )
    },
    "privacy_request": {},
    "privacy_request_event": {
        "fk_privacy_request_event_req_tenant": (
            ["tenant_id", "request_id"],
            "privacy_request",
            ["tenant_id", "id"],
        )
    },
    "deletion_assessment": {
        "fk_deletion_assessment_request_tenant": (
            ["tenant_id", "privacy_request_id"],
            "privacy_request",
            ["tenant_id", "id"],
        ),
        "fk_deletion_assessment_rule_tenant": (
            ["tenant_id", "retention_rule_id"],
            "retention_rule",
            ["tenant_id", "id"],
        ),
    },
    "compliance_control": {},
    "evidence_item": {
        "fk_evidence_item_control_tenant": (
            ["tenant_id", "control_id"],
            "compliance_control",
            ["tenant_id", "id"],
        ),
        "fk_evidence_item_request_tenant": (
            ["tenant_id", "privacy_request_id"],
            "privacy_request",
            ["tenant_id", "id"],
        ),
    },
}

EXPECTED_CHECK_CONSTRAINTS: dict[str, set[str]] = {
    "retention_rule": {
        "ck_retention_rule_version",
        "ck_retention_rule_days",
        "ck_retention_rule_priority",
        "ck_retention_rule_module_scope",
        "ck_retention_rule_anchor_event",
        "ck_retention_rule_action",
        "ck_retention_rule_status",
        "ck_retention_rule_effective_window",
    },
    "processing_record": {
        "ck_processing_record_lawful_basis",
        "ck_processing_record_classification",
        "ck_processing_record_status",
    },
    "legal_hold": {
        "ck_legal_hold_scope_module",
        "ck_legal_hold_subject_scope",
        "ck_legal_hold_status",
        "ck_legal_hold_release_fields",
    },
    "legal_hold_event": {"ck_legal_hold_event_type"},
    "privacy_request": {
        "ck_privacy_request_kind",
        "ck_privacy_request_status",
        "ck_privacy_request_reason_code",
        "ck_privacy_request_closed_outcome",
        "ck_privacy_request_hold_blocking",
        "ck_privacy_request_fulfilment_scope",
        "ck_privacy_request_lifecycle",
    },
    "privacy_request_event": set(),
    "deletion_assessment": {
        "ck_deletion_assessment_dry_run",
        "ck_deletion_assessment_scope_module",
        "ck_deletion_assessment_status",
    },
    "compliance_control": {"ck_compliance_control_status"},
    "evidence_item": {
        "ck_evidence_item_association",
        "ck_evidence_item_type",
        "ck_evidence_item_scan_status",
        "ck_evidence_item_byte_size",
        "ck_evidence_item_status",
        "ck_evidence_item_type_shape",
        "ck_evidence_item_verification_gate",
    },
}

EXPECTED_INDEXES: dict[str, set[str]] = {
    "retention_rule": {
        "ix_retention_rule_scope_class_status",
        "uq_retention_rule_active_key",
    },
    "processing_record": {
        "ix_processing_record_status_class",
        "ix_processing_record_retention_rule",
    },
    "legal_hold": {"ix_legal_hold_active_scope"},
    "legal_hold_event": {"ix_legal_hold_event_hold_time"},
    "privacy_request": {"ix_privacy_request_status_kind_due"},
    "privacy_request_event": {"ix_privacy_request_event_req_time"},
    "deletion_assessment": {
        "ix_deletion_assessment_status_scope",
        "ix_deletion_assessment_request",
        "ix_deletion_assessment_rule",
    },
    "compliance_control": {"ix_compliance_control_framework_status"},
    "evidence_item": {
        "ix_evidence_item_control_status_scan",
        "ix_evidence_item_request_status_scan",
    },
}


def test_orm_models_match_migration_0008_metadata() -> None:
    """Verify ORM metadata (types, nullability, defaults, PKs, UQs, composite FKs, CHECKs, indexes).

    Note: Database-level triggers and GRANT permissions are verified by Migration 0008 tests,
    not by SQLAlchemy ORM metadata.
    """
    model_classes = (
        RetentionRule,
        ProcessingRecord,
        LegalHold,
        LegalHoldEvent,
        PrivacyRequest,
        PrivacyRequestEvent,
        DeletionAssessment,
        ComplianceControl,
        EvidenceItem,
    )
    assert {cls.__tablename__ for cls in model_classes} == set(EXPECTED_SCHEMA)

    for table_name, col_specs in EXPECTED_SCHEMA.items():
        table = Base.metadata.tables[table_name]
        assert set(table.columns.keys()) == set(col_specs)
        assert [c.name for c in table.primary_key.columns] == ["id"]

        for col_name, (
            expected_type,
            expected_nullable,
            expected_has_default,
        ) in col_specs.items():
            col = table.columns[col_name]
            assert isinstance(col.type, expected_type), (
                f"{table_name}.{col_name} type mismatch"
            )
            assert col.nullable is expected_nullable, (
                f"{table_name}.{col_name} nullability mismatch"
            )
            assert (col.server_default is not None) is expected_has_default, (
                f"{table_name}.{col_name} server_default mismatch"
            )
            if isinstance(col.type, DateTime):
                assert col.type.timezone is True

        uq_names = {
            c.name
            for c in table.constraints
            if isinstance(c, UniqueConstraint) and c.name is not None
        }
        assert uq_names == EXPECTED_UNIQUE_CONSTRAINTS[table_name]

        ck_names = {
            c.name
            for c in table.constraints
            if isinstance(c, CheckConstraint) and c.name is not None
        }
        assert ck_names == EXPECTED_CHECK_CONSTRAINTS[table_name]

        # Tenant FK + composite FKs must all use ON DELETE RESTRICT.
        tenant_fks = [
            fk
            for fk in table.foreign_key_constraints
            if fk.column_keys == ["tenant_id"]
        ]
        assert len(tenant_fks) == 1
        assert tenant_fks[0].referred_table.name == "tenant"
        assert tenant_fks[0].ondelete == "RESTRICT"

        composite_fks = {
            fk.name: fk
            for fk in table.foreign_key_constraints
            if len(fk.column_keys) > 1
        }
        assert set(composite_fks) == set(EXPECTED_COMPOSITE_FKS[table_name])
        for fk_name, (local_cols, ref_table, ref_cols) in EXPECTED_COMPOSITE_FKS[
            table_name
        ].items():
            fk = composite_fks[fk_name]
            assert fk.column_keys == local_cols
            assert fk.referred_table.name == ref_table
            assert [el.column.name for el in fk.elements] == ref_cols
            assert fk.ondelete == "RESTRICT"

        ix_by_name = {ix.name: ix for ix in table.indexes}
        assert set(ix_by_name) == EXPECTED_INDEXES[table_name]

    active_ix = next(
        ix
        for ix in Base.metadata.tables["retention_rule"].indexes
        if ix.name == "uq_retention_rule_active_key"
    )
    assert active_ix.unique is True
    assert "status = 'active'" in str(active_ix.dialect_options["postgresql"]["where"])


def test_privacy_ports_contracts_and_subject_ref_parser() -> None:
    assert OWNER_MODULES == frozenset({"vendors", "contracts", "forms", "documents"})
    assert "vault" not in OWNER_MODULES
    assert "completed" not in DELETION_ASSESSMENT_STATUSES
    assert "awaiting_owner_consumer" in DELETION_ASSESSMENT_STATUSES

    tid = uuid.uuid4()
    assert canonical_privacy_lock_key(tid) == f"{tid}:privacy_hold_retention"
    assert parse_subject_ref(f"vendors:{tid}") == ("vendors", str(tid))
    assert parse_subject_ref(f"vendor:{tid}") == ("vendor", str(tid))
    assert parse_subject_ref("subject:sub-123_abc") == ("subject", "sub-123_abc")

    for bad in (
        "",
        "   ",
        "bare_id",
        "vault:" + str(tid),
        "vendors:not-a-uuid",
        "subject:bad space",
    ):
        with pytest.raises(ValidationFailed):
            parse_subject_ref(bad)

    for dto in (
        LegalHoldStatus,
        RetentionCandidateRef,
        RetentionEligibilityAssessment,
        DeletionPlanResult,
        DeletionExecutionResult,
    ):
        assert is_dataclass(dto)


def test_module_local_error_statuses() -> None:
    assert OwnerAdapterNotConfigured().status == 501
    assert ServiceUnavailable().status == 503
    assert RetentionAnchorUnavailable().status == 422
    assert RetentionRuleEffectiveWindowConflict().status == 409


def test_event_allowlist_schemas_and_pii_rejection() -> None:
    assert set(OUTBOX_PAYLOAD_SCHEMAS) == {
        PRIVACY_REQUEST_RECEIVED,
        PRIVACY_REQUEST_VERIFIED,
        PRIVACY_REQUEST_FULFILLED,
        PRIVACY_REQUEST_REJECTED,
        PRIVACY_LEGAL_HOLD_PLACED,
        PRIVACY_LEGAL_HOLD_RELEASED,
        RETENTION_RULE_ACTIVATED,
        RETENTION_DELETION_PLANNED,
    }

    uid = uuid.uuid4()
    assert request_received_payload(
        request_id=uid, kind="erasure", status="received"
    ) == {
        "request_id": str(uid),
        "kind": "erasure",
        "status": "received",
    }
    assert request_verified_payload(
        request_id=uid, kind="access", verification_method="id_doc"
    ) == {"request_id": str(uid), "kind": "access", "verification_method": "id_doc"}
    assert request_fulfilled_payload(
        request_id=uid, kind="erasure", outcome="partially_fulfilled"
    ) == {"request_id": str(uid), "kind": "erasure", "outcome": "partially_fulfilled"}
    assert request_rejected_payload(
        request_id=uid, kind="erasure", reason_code="LEGAL_HOLD_ACTIVE"
    ) == {"request_id": str(uid), "kind": "erasure", "reason_code": "LEGAL_HOLD_ACTIVE"}
    assert legal_hold_placed_payload(
        hold_id=uid, scope_module="all", reason_code="LITIGATION"
    ) == {"hold_id": str(uid), "scope_module": "all", "reason_code": "LITIGATION"}
    assert legal_hold_released_payload(hold_id=uid, scope_module="vendors") == {
        "hold_id": str(uid),
        "scope_module": "vendors",
    }
    assert retention_rule_activated_payload(
        rule_id=uid, rule_key="r1", version=1, module_scope="forms"
    ) == {"rule_id": str(uid), "rule_key": "r1", "version": 1, "module_scope": "forms"}
    assert deletion_planned_payload(
        assessment_id=uid,
        scope_module="all",
        status="awaiting_owner_consumer",
        hold_blocked=False,
    ) == {
        "assessment_id": str(uid),
        "scope_module": "all",
        "status": "awaiting_owner_consumer",
        "hold_blocked": False,
    }

    # Unknown event type, extra fields, missing fields, and wrong types (including bool-as-int) must fail.
    with pytest.raises(ValueError):
        validate_outbox_payload("privacy.unknown", {"request_id": str(uid)})
    with pytest.raises(ValueError):
        validate_outbox_payload(
            PRIVACY_REQUEST_RECEIVED,
            {
                "request_id": str(uid),
                "kind": "erasure",
                "status": "received",
                "email": "a@b.com",
            },
        )
    with pytest.raises(ValueError):
        validate_outbox_payload(PRIVACY_REQUEST_RECEIVED, {"request_id": str(uid)})
    with pytest.raises(ValueError):
        validate_outbox_payload(
            RETENTION_RULE_ACTIVATED,
            {
                "rule_id": str(uid),
                "rule_key": "r1",
                "version": True,
                "module_scope": "forms",
            },
        )
    with pytest.raises(ValueError):
        request_fulfilled_payload(request_id=uid, kind="erasure", outcome="rejected")

    # Audit metadata allowlist accepts safe metadata and rejects unknown keys or nested dicts/lists.
    assert validate_audit_metadata(
        {"status": "received", "hold_blocked": True, "blocking_hold_ids": [str(uid)]}
    ) == {"status": "received", "hold_blocked": True, "blocking_hold_ids": [str(uid)]}

    for bad_meta in (
        {"subject_email": "alice@example.com"},
        {"unexpected_field": "anything"},
        {"status": {"nested": "dict"}},
        {"blocking_hold_ids": [{"email": "alice@example.com"}]},
        {"blocking_hold_ids": ["not-a-uuid"]},
        {"version": True},
    ):
        with pytest.raises(ValueError):
            validate_audit_metadata(bad_meta)


class _FakeSession:
    def __init__(self) -> None:
        self.added: list[Any] = []
        self.committed = False

    def add(self, obj: Any) -> None:
        self.added.append(obj)

    def commit(self) -> None:
        self.committed = True


def test_emit_privacy_event_writes_audit_and_outbox_atomically() -> None:
    session = _FakeSession()
    tid = uuid.uuid4()
    rid = uuid.uuid4()
    actor = uuid.uuid4()

    emit_privacy_event(
        session,  # type: ignore[arg-type]
        tenant_id=tid,
        actor_id=actor,
        actor_kind="human",
        action="privacy.request.create",
        resource_kind="privacy_request",
        resource_id=rid,
        correlation_id="corr-1",
        audit_metadata={"kind": "erasure", "status": "received"},
        outbox_type=PRIVACY_REQUEST_RECEIVED,
        outbox_payload=request_received_payload(
            request_id=rid, kind="erasure", status="received"
        ),
    )

    assert session.committed is False
    assert len(session.added) == 2
    assert isinstance(session.added[0], AuditEvent)
    assert isinstance(session.added[1], OutboxEvent)
    assert session.added[1].schema_version == 1
    assert session.added[1].type == PRIVACY_REQUEST_RECEIVED
    assert session.added[1].payload == {
        "request_id": str(rid),
        "kind": "erasure",
        "status": "received",
    }
