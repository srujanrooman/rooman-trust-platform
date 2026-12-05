"""Processing Inventory (RoPA) service (Step 19 Checkpoint 4.6)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trust.modules.privacy_compliance.events import emit_privacy_event
from trust.modules.privacy_compliance.models import ProcessingRecord, RetentionRule
from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed

DEFAULT_PAGE_LIMIT = 100
MAX_PAGE_LIMIT = 200

VALID_LAWFUL_BASES: frozenset[str] = frozenset(
    {
        "consent",
        "contract",
        "legal_obligation",
        "vital_interests",
        "public_task",
        "legitimate_interests",
    }
)
VALID_DATA_CLASSIFICATIONS: frozenset[str] = frozenset(
    {"public", "internal", "confidential", "restricted"}
)
VALID_STATUSES: frozenset[str] = frozenset({"draft", "active", "retired"})

_ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"draft", "active", "retired"}),
    "active": frozenset({"active", "retired"}),
    "retired": frozenset(),
}

_UNSET = object()


def _now_utc() -> datetime:
    return datetime.now(UTC)


def _check_perm(ctx: PlatformContext, principal: Principal, permission: str) -> None:
    if principal.user_kind == "external":
        raise Forbidden("External users cannot access privacy compliance resources")
    try:
        authorize(principal, permission)
    except Forbidden:
        with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as s:
            record_tenant_event(
                s,
                tenant_id=principal.tenant_id,
                actor_id=principal.user_id,
                actor_kind=principal.kind,
                action="authz.denied",
                resource_kind="processing_record",
                resource_id=None,
                outcome="denied",
                correlation_id=principal.correlation_id,
                metadata={"permission": permission},
            )
        raise


def _require_non_empty(value: Any, field_name: str, *, max_len: int | None = None) -> str:
    if not isinstance(value, str):
        raise ValidationFailed(f"{field_name} must be a non-empty string")
    trimmed = value.strip()
    if not trimmed:
        raise ValidationFailed(f"{field_name} cannot be blank")
    if max_len is not None and len(trimmed) > max_len:
        raise ValidationFailed(f"{field_name} exceeds maximum length of {max_len}")
    return trimmed


def _optional_text(value: Any, field_name: str, *, max_len: int | None = None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValidationFailed(f"{field_name} must be a string")
    trimmed = value.strip()
    if not trimmed:
        return None
    if max_len is not None and len(trimmed) > max_len:
        raise ValidationFailed(f"{field_name} exceeds maximum length of {max_len}")
    return trimmed


def _validate_string_list(value: Any, field_name: str) -> list[str]:
    if not isinstance(value, list) or not value:
        raise ValidationFailed(f"{field_name} must be a non-empty list of strings")
    cleaned: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise ValidationFailed(f"{field_name} items must be non-empty strings")
        cleaned.append(item.strip())
    return cleaned


def _validate_bool(value: Any, field_name: str) -> bool:
    if not isinstance(value, bool):
        raise ValidationFailed(f"{field_name} must be a boolean")
    return value


def validate_processing_record_fields(
    *,
    record_key: str,
    name: str,
    purpose: str,
    lawful_basis: str,
    data_categories: list[str],
    data_subjects: list[str],
    data_classification: str,
    owner_department: str,
    status: str = "draft",
    lawful_basis_notes: str | None = None,
    consent_mechanism: str | None = None,
    cloud_ai_eligible: bool = False,
    cross_border_transfer: bool = False,
    transfer_safeguards: str | None = None,
) -> dict[str, Any]:
    clean_key = _require_non_empty(record_key, "record_key", max_len=80)
    clean_name = _require_non_empty(name, "name", max_len=200)
    clean_purpose = _require_non_empty(purpose, "purpose")
    if lawful_basis not in VALID_LAWFUL_BASES:
        raise ValidationFailed(f"Unsupported lawful_basis: {lawful_basis}")
    if data_classification not in VALID_DATA_CLASSIFICATIONS:
        raise ValidationFailed(f"Unsupported data_classification: {data_classification}")
    if status not in VALID_STATUSES:
        raise ValidationFailed(f"Unsupported status: {status}")
    clean_dept = _require_non_empty(owner_department, "owner_department", max_len=120)

    return {
        "record_key": clean_key,
        "name": clean_name,
        "purpose": clean_purpose,
        "lawful_basis": lawful_basis,
        "lawful_basis_notes": _optional_text(lawful_basis_notes, "lawful_basis_notes"),
        "consent_mechanism": _optional_text(consent_mechanism, "consent_mechanism", max_len=200),
        "data_categories": _validate_string_list(data_categories, "data_categories"),
        "data_subjects": _validate_string_list(data_subjects, "data_subjects"),
        "data_classification": data_classification,
        "owner_department": clean_dept,
        "cloud_ai_eligible": _validate_bool(cloud_ai_eligible, "cloud_ai_eligible"),
        "cross_border_transfer": _validate_bool(cross_border_transfer, "cross_border_transfer"),
        "transfer_safeguards": _optional_text(transfer_safeguards, "transfer_safeguards"),
        "status": status,
    }


def _verify_tenant_retention_rule(
    session: Session, tenant_id: uuid.UUID, retention_rule_id: uuid.UUID
) -> None:
    rule_id = session.execute(
        select(RetentionRule.id).where(
            RetentionRule.tenant_id == tenant_id,
            RetentionRule.id == retention_rule_id,
        )
    ).scalar_one_or_none()
    if rule_id is None:
        raise NotFound("Retention rule not found")


def _record_view(row: ProcessingRecord) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "record_key": row.record_key,
        "name": row.name,
        "purpose": row.purpose,
        "lawful_basis": row.lawful_basis,
        "lawful_basis_notes": row.lawful_basis_notes,
        "consent_mechanism": row.consent_mechanism,
        "data_categories": list(row.data_categories),
        "data_subjects": list(row.data_subjects),
        "data_classification": row.data_classification,
        "owner_department": row.owner_department,
        "cloud_ai_eligible": row.cloud_ai_eligible,
        "cross_border_transfer": row.cross_border_transfer,
        "transfer_safeguards": row.transfer_safeguards,
        "retention_rule_id": str(row.retention_rule_id) if row.retention_rule_id else None,
        "status": row.status,
        "created_by": str(row.created_by),
        "created_at": row.created_at.isoformat(),
        "updated_at": row.updated_at.isoformat(),
    }


def create_processing_record(
    ctx: PlatformContext,
    principal: Principal,
    *,
    record_key: str,
    name: str,
    purpose: str,
    lawful_basis: str,
    data_categories: list[str],
    data_subjects: list[str],
    data_classification: str,
    owner_department: str,
    status: str = "draft",
    lawful_basis_notes: str | None = None,
    consent_mechanism: str | None = None,
    cloud_ai_eligible: bool = False,
    cross_border_transfer: bool = False,
    transfer_safeguards: str | None = None,
    retention_rule_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    _check_perm(ctx, principal, "privacy.inventory.manage")
    cleaned = validate_processing_record_fields(
        record_key=record_key,
        name=name,
        purpose=purpose,
        lawful_basis=lawful_basis,
        data_categories=data_categories,
        data_subjects=data_subjects,
        data_classification=data_classification,
        owner_department=owner_department,
        status=status,
        lawful_basis_notes=lawful_basis_notes,
        consent_mechanism=consent_mechanism,
        cloud_ai_eligible=cloud_ai_eligible,
        cross_border_transfer=cross_border_transfer,
        transfer_safeguards=transfer_safeguards,
    )
    if retention_rule_id is not None and not isinstance(retention_rule_id, uuid.UUID):
        raise ValidationFailed("retention_rule_id must be a valid UUID")

    now = _now_utc()
    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        existing = session.execute(
            select(ProcessingRecord.id).where(
                ProcessingRecord.tenant_id == principal.tenant_id,
                ProcessingRecord.record_key == cleaned["record_key"],
            )
        ).scalar_one_or_none()
        if existing is not None:
            raise Conflict(f"Processing record key '{cleaned['record_key']}' already exists")

        if retention_rule_id is not None:
            _verify_tenant_retention_rule(session, principal.tenant_id, retention_rule_id)

        record = ProcessingRecord(
            tenant_id=principal.tenant_id,
            retention_rule_id=retention_rule_id,
            created_by=principal.user_id,
            created_at=now,
            updated_at=now,
            **cleaned,
        )
        session.add(record)
        try:
            session.flush()
        except IntegrityError as exc:
            raise Conflict(
                f"Processing record key '{cleaned['record_key']}' already exists"
            ) from exc

        emit_privacy_event(
            session,
            tenant_id=principal.tenant_id,
            actor_id=principal.user_id,
            actor_kind=principal.kind,
            action="privacy.inventory.create",
            resource_kind="processing_record",
            resource_id=record.id,
            correlation_id=principal.correlation_id,
            audit_metadata={
                "status": record.status,
                "data_classification": record.data_classification,
            },
        )
        return _record_view(record)


def update_processing_record(
    ctx: PlatformContext,
    principal: Principal,
    *,
    record_id: uuid.UUID,
    name: Any = _UNSET,
    purpose: Any = _UNSET,
    lawful_basis: Any = _UNSET,
    lawful_basis_notes: Any = _UNSET,
    consent_mechanism: Any = _UNSET,
    data_categories: Any = _UNSET,
    data_subjects: Any = _UNSET,
    data_classification: Any = _UNSET,
    owner_department: Any = _UNSET,
    cloud_ai_eligible: Any = _UNSET,
    cross_border_transfer: Any = _UNSET,
    transfer_safeguards: Any = _UNSET,
    retention_rule_id: Any = _UNSET,
    status: Any = _UNSET,
) -> dict[str, Any]:
    _check_perm(ctx, principal, "privacy.inventory.manage")

    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        record = session.execute(
            select(ProcessingRecord)
            .where(
                ProcessingRecord.tenant_id == principal.tenant_id,
                ProcessingRecord.id == record_id,
            )
            .with_for_update()
        ).scalar_one_or_none()
        if record is None:
            raise NotFound("Processing record not found")

        if record.status == "retired":
            raise Conflict("Retired processing records cannot be modified")

        from_status = record.status
        next_status = record.status
        if status is not _UNSET:
            if status not in VALID_STATUSES:
                raise ValidationFailed(f"Unsupported status: {status}")
            if status not in _ALLOWED_TRANSITIONS[record.status]:
                raise Conflict(
                    f"Cannot transition processing record from {record.status} to {status}"
                )
            next_status = status

        if name is not _UNSET:
            record.name = _require_non_empty(name, "name", max_len=200)
        if purpose is not _UNSET:
            record.purpose = _require_non_empty(purpose, "purpose")
        if lawful_basis is not _UNSET:
            if lawful_basis not in VALID_LAWFUL_BASES:
                raise ValidationFailed(f"Unsupported lawful_basis: {lawful_basis}")
            record.lawful_basis = lawful_basis
        if lawful_basis_notes is not _UNSET:
            record.lawful_basis_notes = _optional_text(lawful_basis_notes, "lawful_basis_notes")
        if consent_mechanism is not _UNSET:
            record.consent_mechanism = _optional_text(
                consent_mechanism, "consent_mechanism", max_len=200
            )
        if data_categories is not _UNSET:
            record.data_categories = _validate_string_list(data_categories, "data_categories")
        if data_subjects is not _UNSET:
            record.data_subjects = _validate_string_list(data_subjects, "data_subjects")
        if data_classification is not _UNSET:
            if data_classification not in VALID_DATA_CLASSIFICATIONS:
                raise ValidationFailed(f"Unsupported data_classification: {data_classification}")
            record.data_classification = data_classification
        if owner_department is not _UNSET:
            record.owner_department = _require_non_empty(
                owner_department, "owner_department", max_len=120
            )
        if cloud_ai_eligible is not _UNSET:
            record.cloud_ai_eligible = _validate_bool(cloud_ai_eligible, "cloud_ai_eligible")
        if cross_border_transfer is not _UNSET:
            record.cross_border_transfer = _validate_bool(
                cross_border_transfer, "cross_border_transfer"
            )
        if transfer_safeguards is not _UNSET:
            record.transfer_safeguards = _optional_text(transfer_safeguards, "transfer_safeguards")
        if retention_rule_id is not _UNSET:
            if retention_rule_id is not None:
                if not isinstance(retention_rule_id, uuid.UUID):
                    raise ValidationFailed("retention_rule_id must be a valid UUID")
                _verify_tenant_retention_rule(session, principal.tenant_id, retention_rule_id)
            record.retention_rule_id = retention_rule_id

        record.status = next_status
        record.updated_at = _now_utc()

        emit_privacy_event(
            session,
            tenant_id=principal.tenant_id,
            actor_id=principal.user_id,
            actor_kind=principal.kind,
            action="privacy.inventory.update",
            resource_kind="processing_record",
            resource_id=record.id,
            correlation_id=principal.correlation_id,
            audit_metadata={
                "from_status": from_status,
                "to_status": record.status,
                "data_classification": record.data_classification,
            },
        )
        return _record_view(record)


def get_processing_record(
    ctx: PlatformContext,
    principal: Principal,
    *,
    record_id: uuid.UUID,
) -> dict[str, Any]:
    _check_perm(ctx, principal, "privacy.read")
    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        record = session.execute(
            select(ProcessingRecord).where(
                ProcessingRecord.tenant_id == principal.tenant_id,
                ProcessingRecord.id == record_id,
            )
        ).scalar_one_or_none()
        if record is None:
            raise NotFound("Processing record not found")
        return _record_view(record)


def list_processing_records(
    ctx: PlatformContext,
    principal: Principal,
    *,
    status: str | None = None,
    data_classification: str | None = None,
    limit: int = DEFAULT_PAGE_LIMIT,
    offset: int = 0,
) -> list[dict[str, Any]]:
    _check_perm(ctx, principal, "privacy.read")
    if limit < 1 or limit > MAX_PAGE_LIMIT:
        raise ValidationFailed(f"limit must be between 1 and {MAX_PAGE_LIMIT}")
    if offset < 0:
        raise ValidationFailed("offset must be >= 0")
    if status is not None and status not in VALID_STATUSES:
        raise ValidationFailed(f"Unsupported status filter: {status}")
    if data_classification is not None and data_classification not in VALID_DATA_CLASSIFICATIONS:
        raise ValidationFailed(f"Unsupported data_classification filter: {data_classification}")

    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        stmt = select(ProcessingRecord).where(ProcessingRecord.tenant_id == principal.tenant_id)
        if status is not None:
            stmt = stmt.where(ProcessingRecord.status == status)
        if data_classification is not None:
            stmt = stmt.where(ProcessingRecord.data_classification == data_classification)
        rows = list(
            session.execute(
                stmt.order_by(ProcessingRecord.created_at.desc(), ProcessingRecord.id.asc())
                .limit(limit)
                .offset(offset)
            ).scalars()
        )
        return [_record_view(row) for row in rows]
