"""Foundational PII-safe audit and outbox event helpers for Privacy & Compliance."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from trust.platform.audit.service import record_tenant_event
from trust.shared.outbox import OutboxEvent

PRIVACY_REQUEST_RECEIVED = "privacy.request.received"
PRIVACY_REQUEST_VERIFIED = "privacy.request.verified"
PRIVACY_REQUEST_FULFILLED = "privacy.request.fulfilled"
PRIVACY_REQUEST_REJECTED = "privacy.request.rejected"
PRIVACY_LEGAL_HOLD_PLACED = "privacy.legal_hold.placed"
PRIVACY_LEGAL_HOLD_RELEASED = "privacy.legal_hold.released"
RETENTION_RULE_ACTIVATED = "retention.rule.activated"
RETENTION_DELETION_PLANNED = "retention.deletion.planned"

# Exact SDD-approved outbox payload schemas (key -> expected Python type).
OUTBOX_PAYLOAD_SCHEMAS: dict[str, dict[str, type[Any]]] = {
    PRIVACY_REQUEST_RECEIVED: {"request_id": str, "kind": str, "status": str},
    PRIVACY_REQUEST_VERIFIED: {"request_id": str, "kind": str, "verification_method": str},
    PRIVACY_REQUEST_FULFILLED: {"request_id": str, "kind": str, "outcome": str},
    PRIVACY_REQUEST_REJECTED: {"request_id": str, "kind": str, "reason_code": str},
    PRIVACY_LEGAL_HOLD_PLACED: {"hold_id": str, "scope_module": str, "reason_code": str},
    PRIVACY_LEGAL_HOLD_RELEASED: {"hold_id": str, "scope_module": str},
    RETENTION_RULE_ACTIVATED: {
        "rule_id": str,
        "rule_key": str,
        "version": int,
        "module_scope": str,
    },
    RETENTION_DELETION_PLANNED: {
        "assessment_id": str,
        "scope_module": str,
        "status": str,
        "hold_blocked": bool,
    },
}

# Explicit allowlist of safe, PII-free audit metadata fields.
ALLOWED_AUDIT_METADATA_FIELDS: dict[str, str] = {
    "status": "str",
    "from_status": "str",
    "to_status": "str",
    "kind": "str",
    "outcome": "str",
    "reason_code": "str",
    "scope_module": "str",
    "rule_key": "str",
    "version": "int",
    "module_scope": "str",
    "hold_blocked": "bool",
    "legal_hold_blocked": "bool",
    "blocking_hold_ids": "uuid_list",
    "conflict_rule_ids": "uuid_list",
    "verification_method": "str",
    "evidence_kind": "str",
    "verified_ref_id": "str",
    "mode": "str",
    "scan_status": "str",
    "evidence_type": "str",
    "data_classification": "str",
    "framework": "str",
    "stale_count": "int",
}


def _check_scalar_type(value: Any, expected: type[Any], field_name: str) -> None:
    if expected is int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"Field '{field_name}' must be an int")
    elif expected is bool:
        if not isinstance(value, bool):
            raise ValueError(f"Field '{field_name}' must be a bool")
    elif not isinstance(value, expected):
        raise ValueError(f"Field '{field_name}' must be {expected.__name__}")


def validate_outbox_payload(outbox_type: str, payload: dict[str, Any] | None) -> dict[str, Any]:
    """Validate an outbox payload against the exact SDD allowlist for `outbox_type`."""
    schema = OUTBOX_PAYLOAD_SCHEMAS.get(outbox_type)
    if schema is None:
        raise ValueError(f"Unknown privacy outbox event type: {outbox_type}")
    if not isinstance(payload, dict):
        raise ValueError(f"Outbox payload for '{outbox_type}' must be a dict")

    keys = set(payload.keys())
    expected_keys = set(schema.keys())
    extra_keys = keys - expected_keys
    if extra_keys:
        raise ValueError(
            f"Disallowed outbox payload fields for '{outbox_type}': {sorted(extra_keys)}"
        )
    missing_keys = expected_keys - keys
    if missing_keys:
        raise ValueError(
            f"Missing required outbox payload fields for '{outbox_type}': {sorted(missing_keys)}"
        )

    validated: dict[str, Any] = {}
    for key, expected_type in schema.items():
        val = payload[key]
        _check_scalar_type(val, expected_type, key)
        validated[key] = val

    if outbox_type == PRIVACY_REQUEST_FULFILLED and validated["outcome"] not in (
        "fulfilled",
        "partially_fulfilled",
    ):
        raise ValueError(f"Unsupported fulfilled outbox outcome: {validated['outcome']}")
    return validated


def validate_audit_metadata(meta: dict[str, Any] | None) -> dict[str, Any]:
    """Validate audit metadata against an explicit PII-free allowlist (no nested dicts)."""
    if meta is None:
        return {}
    if not isinstance(meta, dict):
        raise ValueError("Audit metadata must be a dict")

    validated: dict[str, Any] = {}
    for key, value in meta.items():
        if key not in ALLOWED_AUDIT_METADATA_FIELDS:
            raise ValueError(f"Disallowed audit metadata field: {key}")
        kind = ALLOWED_AUDIT_METADATA_FIELDS[key]
        if kind == "str":
            _check_scalar_type(value, str, key)
            validated[key] = value
        elif kind == "int":
            _check_scalar_type(value, int, key)
            validated[key] = value
        elif kind == "bool":
            _check_scalar_type(value, bool, key)
            validated[key] = value
        elif kind == "uuid_list":
            if not isinstance(value, (list, tuple)):
                raise ValueError(f"Field '{key}' must be a list of UUID strings")
            cleaned_ids: list[str] = []
            for item in value:
                if not isinstance(item, str):
                    raise ValueError(f"Field '{key}' elements must be UUID strings")
                uuid.UUID(item)
                cleaned_ids.append(item)
            validated[key] = cleaned_ids
    return validated


def emit_privacy_event(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    actor_kind: str,
    action: str,
    resource_kind: str,
    resource_id: uuid.UUID | None,
    correlation_id: str,
    outcome: str = "success",
    audit_metadata: dict[str, Any] | None = None,
    outbox_type: str | None = None,
    outbox_payload: dict[str, Any] | None = None,
) -> None:
    """Record a tenant audit event and optional outbox event in the caller's transaction."""
    clean_audit_meta = validate_audit_metadata(audit_metadata)
    clean_outbox_payload = (
        validate_outbox_payload(outbox_type, outbox_payload) if outbox_type is not None else None
    )

    record_tenant_event(
        session,
        tenant_id=tenant_id,
        actor_id=actor_id,
        actor_kind=actor_kind,
        action=action,
        resource_kind=resource_kind,
        resource_id=resource_id,
        outcome=outcome,
        correlation_id=correlation_id,
        metadata=clean_audit_meta,
    )
    if outbox_type is not None and clean_outbox_payload is not None:
        session.add(
            OutboxEvent(
                tenant_id=tenant_id,
                type=outbox_type,
                schema_version=1,
                payload=clean_outbox_payload,
                correlation_id=correlation_id,
            )
        )


def request_received_payload(*, request_id: uuid.UUID, kind: str, status: str) -> dict[str, Any]:
    return validate_outbox_payload(
        PRIVACY_REQUEST_RECEIVED,
        {"request_id": str(request_id), "kind": kind, "status": status},
    )


def request_verified_payload(
    *, request_id: uuid.UUID, kind: str, verification_method: str
) -> dict[str, Any]:
    return validate_outbox_payload(
        PRIVACY_REQUEST_VERIFIED,
        {
            "request_id": str(request_id),
            "kind": kind,
            "verification_method": verification_method,
        },
    )


def request_fulfilled_payload(*, request_id: uuid.UUID, kind: str, outcome: str) -> dict[str, Any]:
    return validate_outbox_payload(
        PRIVACY_REQUEST_FULFILLED,
        {"request_id": str(request_id), "kind": kind, "outcome": outcome},
    )


def request_rejected_payload(
    *, request_id: uuid.UUID, kind: str, reason_code: str
) -> dict[str, Any]:
    return validate_outbox_payload(
        PRIVACY_REQUEST_REJECTED,
        {"request_id": str(request_id), "kind": kind, "reason_code": reason_code},
    )


def legal_hold_placed_payload(
    *, hold_id: uuid.UUID, scope_module: str, reason_code: str
) -> dict[str, Any]:
    return validate_outbox_payload(
        PRIVACY_LEGAL_HOLD_PLACED,
        {"hold_id": str(hold_id), "scope_module": scope_module, "reason_code": reason_code},
    )


def legal_hold_released_payload(*, hold_id: uuid.UUID, scope_module: str) -> dict[str, Any]:
    return validate_outbox_payload(
        PRIVACY_LEGAL_HOLD_RELEASED,
        {"hold_id": str(hold_id), "scope_module": scope_module},
    )


def retention_rule_activated_payload(
    *, rule_id: uuid.UUID, rule_key: str, version: int, module_scope: str
) -> dict[str, Any]:
    return validate_outbox_payload(
        RETENTION_RULE_ACTIVATED,
        {
            "rule_id": str(rule_id),
            "rule_key": rule_key,
            "version": version,
            "module_scope": module_scope,
        },
    )


def deletion_planned_payload(
    *, assessment_id: uuid.UUID, scope_module: str, status: str, hold_blocked: bool
) -> dict[str, Any]:
    return validate_outbox_payload(
        RETENTION_DELETION_PLANNED,
        {
            "assessment_id": str(assessment_id),
            "scope_module": scope_module,
            "status": status,
            "hold_blocked": hold_blocked,
        },
    )
