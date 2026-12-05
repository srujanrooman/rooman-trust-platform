"""DSAR (Data Subject Access Request) management service (Step 19 Checkpoint 4.9)."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trust.modules.privacy_compliance.events import (
    PRIVACY_REQUEST_FULFILLED,
    PRIVACY_REQUEST_RECEIVED,
    PRIVACY_REQUEST_REJECTED,
    PRIVACY_REQUEST_VERIFIED,
    emit_privacy_event,
    request_fulfilled_payload,
    request_received_payload,
    request_rejected_payload,
    request_verified_payload,
)
from trust.modules.privacy_compliance.holds import (
    SqlAlchemyLegalHoldPort,
    acquire_privacy_advisory_lock,
)
from trust.modules.privacy_compliance.models import (
    EvidenceItem,
    PrivacyRequest,
    PrivacyRequestEvent,
)
from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed
from trust.shared.privacy_ports import (
    OWNER_MODULES,
    LegalHoldPort,
    parse_subject_ref,
)

DEFAULT_PAGE_LIMIT = 100
MAX_PAGE_LIMIT = 200

VALID_KINDS: frozenset[str] = frozenset(
    {"access", "erasure", "rectification", "portability", "restriction"}
)
VALID_STATUSES: frozenset[str] = frozenset(
    {
        "received",
        "identity_verified",
        "in_progress",
        "fulfilled",
        "partially_fulfilled",
        "rejected",
        "closed",
    }
)
VALID_REASON_CODES: frozenset[str] = frozenset(
    {
        "IDENTITY_UNVERIFIED",
        "DUPLICATE_REQUEST",
        "EXEMPT_STATUTORY",
        "LEGAL_HOLD_ACTIVE",
        "EXCESSIVE_OR_UNFOUNDED",
        "SUBJECT_NOT_FOUND",
        "REQUEST_WITHDRAWN",
    }
)
_TERMINAL_OUTCOMES = ("fulfilled", "partially_fulfilled", "rejected")
_ORDERED_OWNER_MODULES = ("vendors", "contracts", "forms", "documents")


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
                resource_kind="privacy_request",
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


def validate_fulfilment_scope(scope: Any) -> dict[str, Any]:
    """Validate structured `fulfilment_scope_json` against SDD §4.3."""
    if not isinstance(scope, dict):
        raise ValidationFailed("fulfilment_scope_json must be a JSON object")
    if scope.get("mode") != "manual_documented":
        raise ValidationFailed("fulfilment_scope_json.mode must be 'manual_documented'")

    modules_covered = scope.get("modules_covered")
    if not isinstance(modules_covered, list) or not modules_covered:
        raise ValidationFailed("fulfilment_scope_json.modules_covered must be a non-empty list")
    clean_modules: list[str] = []
    for mod in modules_covered:
        if not isinstance(mod, str) or mod not in OWNER_MODULES:
            raise ValidationFailed(f"Unsupported module in modules_covered: {mod!r}")
        if mod not in clean_modules:
            clean_modules.append(mod)

    actions_recorded = scope.get("actions_recorded")
    if not isinstance(actions_recorded, list) or not actions_recorded:
        raise ValidationFailed("fulfilment_scope_json.actions_recorded must be a non-empty list")
    clean_actions: list[dict[str, Any]] = []
    for item in actions_recorded:
        if not isinstance(item, dict):
            raise ValidationFailed("actions_recorded items must be objects")
        mod = item.get("module")
        if not isinstance(mod, str) or mod not in OWNER_MODULES:
            raise ValidationFailed(f"Unsupported module in actions_recorded: {mod!r}")
        action_taken = _require_non_empty(item.get("action_taken"), "action_taken")
        record_count = item.get("record_count")
        if isinstance(record_count, bool) or not isinstance(record_count, int) or record_count < 0:
            raise ValidationFailed("actions_recorded.record_count must be an integer >= 0")
        ticket_ref = _require_non_empty(item.get("manual_ticket_ref"), "manual_ticket_ref")
        clean_actions.append(
            {
                "module": mod,
                "action_taken": action_taken,
                "record_count": record_count,
                "manual_ticket_ref": ticket_ref,
            }
        )

    if scope.get("hold_checked") is not True:
        raise ValidationFailed("fulfilment_scope_json.hold_checked must be true")

    return {
        "mode": "manual_documented",
        "modules_covered": clean_modules,
        "actions_recorded": clean_actions,
        "hold_checked": True,
        "blocking_hold_ids": [],
    }


def _verify_fulfilment_evidence_ref(
    ctx: PlatformContext,
    session: Session,
    *,
    tenant_id: uuid.UUID,
    request_id: uuid.UUID,
    evidence_ref: str,
) -> tuple[str, str, str]:
    clean_ref = _require_non_empty(evidence_ref, "fulfilment_evidence_ref", max_len=500)
    if any(ch.isspace() for ch in clean_ref):
        raise ValidationFailed("fulfilment_evidence_ref must not contain whitespace")

    if clean_ref.startswith("evidence:"):
        raw_id = clean_ref[len("evidence:") :]
        try:
            ev_id = uuid.UUID(raw_id)
        except ValueError as exc:
            raise ValidationFailed("evidence:<uuid> requires a valid UUID") from exc
        if str(ev_id) != raw_id.lower():
            raise ValidationFailed("evidence:<uuid> must use canonical UUID format")
        item = session.execute(
            select(EvidenceItem).where(
                EvidenceItem.tenant_id == tenant_id,
                EvidenceItem.id == ev_id,
            )
        ).scalar_one_or_none()
        if item is None or item.privacy_request_id != request_id:
            raise ValidationFailed(
                "Evidence item does not exist or is not associated with this DSAR"
            )
        if item.status not in ("collected", "verified"):
            raise ValidationFailed(f"Evidence item in status '{item.status}' cannot fulfil a DSAR")
        if item.evidence_type == "uploaded_file":
            if item.scan_status != "clean" or item.storage_key is None:
                raise ValidationFailed("Uploaded evidence item must have scan_status='clean'")
            try:
                released_bytes = ctx.objects.get(ctx.objects.released, item.storage_key)
            except Exception as exc:
                raise ValidationFailed(
                    "Uploaded evidence object is missing from released storage"
                ) from exc
            if item.sha256 is None or hashlib.sha256(released_bytes).hexdigest() != item.sha256:
                raise ValidationFailed("Uploaded evidence object failed integrity verification")
            if item.sha256 is None or hashlib.sha256(released_bytes).hexdigest() != item.sha256:
                raise ValidationFailed("Uploaded evidence object failed integrity verification")
        return clean_ref, "evidence_item", str(item.id)

    if clean_ref.startswith("trust-object://"):
        parsed = urlsplit(clean_ref)
        if parsed.scheme != "trust-object" or parsed.netloc != str(tenant_id):
            raise ValidationFailed("trust-object:// ref must match caller tenant")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValidationFailed("Invalid trust-object:// evidence reference")
        if "\\" in parsed.path or "%" in parsed.path:
            raise ValidationFailed("Encoded or backslash paths are forbidden in evidence_ref")
        expected_prefix = f"/privacy/dsar/{request_id}/"
        if not parsed.path.startswith(expected_prefix) or len(parsed.path) <= len(expected_prefix):
            raise ValidationFailed(
                "trust-object:// DSAR evidence ref must reside under /privacy/dsar/<request_id>/"
            )
        segments = parsed.path.split("/")[1:]
        if any(seg in ("", ".", "..") for seg in segments):
            raise ValidationFailed("Invalid path segments in trust-object:// evidence ref")
        obj_key = f"{tenant_id}{parsed.path}"
        try:
            ctx.objects.get(ctx.objects.released, obj_key)
        except Exception as exc:
            raise ValidationFailed("Referenced DSAR object not found in released storage") from exc
        return clean_ref, "trust_object", segments[-1]

    raise ValidationFailed(
        "fulfilment_evidence_ref must be 'evidence:<uuid>' or 'trust-object://<tenant_id>/privacy/dsar/<request_id>/<object_id>'"
    )


def _check_dsar_holds(
    session: Session,
    hold_port: LegalHoldPort,
    tenant_id: uuid.UUID,
    subject_ref: str,
) -> list[str]:
    prefix, canonical_val = parse_subject_ref(subject_ref)
    normalized_ref = f"{prefix}:{canonical_val}"
    hold_ids: list[uuid.UUID] = []

    if prefix in OWNER_MODULES:
        status = hold_port.has_active_hold(
            session,
            tenant_id,
            subject_module=prefix,
            subject_id=uuid.UUID(canonical_val),
            subject_ref=normalized_ref,
        )
        hold_ids.extend(status.hold_ids)
    else:
        for mod in _ORDERED_OWNER_MODULES:
            status = hold_port.has_active_hold(
                session,
                tenant_id,
                subject_module=mod,
                subject_ref=normalized_ref,
            )
            for hid in status.hold_ids:
                if hid not in hold_ids:
                    hold_ids.append(hid)

    hold_ids.sort()
    return [str(hid) for hid in hold_ids]


def _request_view(row: PrivacyRequest) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "request_number": row.request_number,
        "kind": row.kind,
        "subject_ref": row.subject_ref,
        "subject_email": row.subject_email,
        "requester_name": row.requester_name,
        "status": row.status,
        "identity_verified_by": str(row.identity_verified_by) if row.identity_verified_by else None,
        "identity_verified_at": row.identity_verified_at.isoformat()
        if row.identity_verified_at
        else None,
        "verification_method": row.verification_method,
        "verification_notes": row.verification_notes,
        "due_at": row.due_at.isoformat() if row.due_at else None,
        "legal_hold_blocked": row.legal_hold_blocked,
        "blocking_hold_ids": list(row.blocking_hold_ids),
        "fulfilment_scope_json": row.fulfilment_scope_json,
        "fulfilment_evidence_ref": row.fulfilment_evidence_ref,
        "reason_code": row.reason_code,
        "outcome_reason": row.outcome_reason,
        "closed_outcome": row.closed_outcome,
        "created_by": str(row.created_by),
        "created_at": row.created_at.isoformat(),
        "updated_at": row.updated_at.isoformat(),
        "closed_at": row.closed_at.isoformat() if row.closed_at else None,
    }


def _request_event_view(ev: PrivacyRequestEvent) -> dict[str, Any]:
    return {
        "id": str(ev.id),
        "request_id": str(ev.request_id),
        "from_status": ev.from_status,
        "to_status": ev.to_status,
        "actor_id": str(ev.actor_id),
        "actor_kind": ev.actor_kind,
        "action": ev.action,
        "reason_code": ev.reason_code,
        "reason": ev.reason,
        "evidence_ref": ev.evidence_ref,
        "metadata_json": ev.metadata_json,
        "occurred_at": ev.occurred_at.isoformat(),
    }


def create_privacy_request(
    ctx: PlatformContext,
    principal: Principal,
    *,
    request_number: str,
    kind: str,
    subject_ref: str,
    subject_email: str | None = None,
    requester_name: str | None = None,
    due_at: datetime | None = None,
) -> dict[str, Any]:
    _check_perm(ctx, principal, "privacy.request.manage")
    clean_num = _require_non_empty(request_number, "request_number", max_len=80)
    if kind not in VALID_KINDS:
        raise ValidationFailed(f"Unsupported DSAR kind: {kind}")
    prefix, canonical_val = parse_subject_ref(subject_ref.strip())
    normalized_ref = f"{prefix}:{canonical_val}"
    clean_email = _optional_text(subject_email, "subject_email", max_len=320)
    clean_name = _optional_text(requester_name, "requester_name", max_len=200)

    now = _now_utc()
    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        existing = session.execute(
            select(PrivacyRequest.id).where(
                PrivacyRequest.tenant_id == principal.tenant_id,
                PrivacyRequest.request_number == clean_num,
            )
        ).scalar_one_or_none()
        if existing is not None:
            raise Conflict(f"Privacy request number '{clean_num}' already exists")

        req = PrivacyRequest(
            tenant_id=principal.tenant_id,
            request_number=clean_num,
            kind=kind,
            subject_ref=normalized_ref,
            subject_email=clean_email,
            requester_name=clean_name,
            status="received",
            due_at=due_at,
            legal_hold_blocked=False,
            blocking_hold_ids=[],
            created_by=principal.user_id,
            created_at=now,
            updated_at=now,
        )
        session.add(req)
        try:
            session.flush()
        except IntegrityError as exc:
            raise Conflict(f"Privacy request number '{clean_num}' already exists") from exc

        session.add(
            PrivacyRequestEvent(
                tenant_id=principal.tenant_id,
                request_id=req.id,
                from_status=None,
                to_status="received",
                actor_id=principal.user_id,
                actor_kind=principal.kind,
                action="create",
                metadata_json={"kind": req.kind},
                occurred_at=now,
            )
        )
        emit_privacy_event(
            session,
            tenant_id=principal.tenant_id,
            actor_id=principal.user_id,
            actor_kind=principal.kind,
            action="privacy.request.create",
            resource_kind="privacy_request",
            resource_id=req.id,
            correlation_id=principal.correlation_id,
            audit_metadata={"kind": req.kind, "status": req.status},
            outbox_type=PRIVACY_REQUEST_RECEIVED,
            outbox_payload=request_received_payload(
                request_id=req.id, kind=req.kind, status=req.status
            ),
        )
        return _request_view(req)


def verify_request_identity(
    ctx: PlatformContext,
    principal: Principal,
    *,
    request_id: uuid.UUID,
    verification_method: str,
    verification_notes: str | None = None,
) -> dict[str, Any]:
    _check_perm(ctx, principal, "privacy.request.manage")
    if principal.kind != "human":
        raise Forbidden("Human principal required to verify DSAR identity")
    clean_method = _require_non_empty(verification_method, "verification_method", max_len=60)
    clean_notes = _optional_text(verification_notes, "verification_notes")

    now = _now_utc()
    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        req = session.execute(
            select(PrivacyRequest)
            .where(
                PrivacyRequest.tenant_id == principal.tenant_id,
                PrivacyRequest.id == request_id,
            )
            .with_for_update()
        ).scalar_one_or_none()
        if req is None:
            raise NotFound("Privacy request not found")
        if req.status != "received":
            raise Conflict(f"Cannot verify identity for DSAR in status '{req.status}'")

        req.status = "identity_verified"
        req.identity_verified_by = principal.user_id
        req.identity_verified_at = now
        req.verification_method = clean_method
        req.verification_notes = clean_notes
        req.updated_at = now

        session.add(
            PrivacyRequestEvent(
                tenant_id=principal.tenant_id,
                request_id=req.id,
                from_status="received",
                to_status="identity_verified",
                actor_id=principal.user_id,
                actor_kind=principal.kind,
                action="verify_identity",
                metadata_json={"verification_method": clean_method},
                occurred_at=now,
            )
        )
        emit_privacy_event(
            session,
            tenant_id=principal.tenant_id,
            actor_id=principal.user_id,
            actor_kind=principal.kind,
            action="privacy.request.verify_identity",
            resource_kind="privacy_request",
            resource_id=req.id,
            correlation_id=principal.correlation_id,
            audit_metadata={
                "from_status": "received",
                "to_status": req.status,
                "kind": req.kind,
                "verification_method": clean_method,
            },
            outbox_type=PRIVACY_REQUEST_VERIFIED,
            outbox_payload=request_verified_payload(
                request_id=req.id,
                kind=req.kind,
                verification_method=clean_method,
            ),
        )
        return _request_view(req)


def start_privacy_request(
    ctx: PlatformContext,
    principal: Principal,
    *,
    request_id: uuid.UUID,
) -> dict[str, Any]:
    _check_perm(ctx, principal, "privacy.request.manage")

    now = _now_utc()
    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        req = session.execute(
            select(PrivacyRequest)
            .where(
                PrivacyRequest.tenant_id == principal.tenant_id,
                PrivacyRequest.id == request_id,
            )
            .with_for_update()
        ).scalar_one_or_none()
        if req is None:
            raise NotFound("Privacy request not found")
        if req.status != "identity_verified":
            raise Conflict(f"Cannot start DSAR in status '{req.status}'")

        req.status = "in_progress"
        req.updated_at = now

        session.add(
            PrivacyRequestEvent(
                tenant_id=principal.tenant_id,
                request_id=req.id,
                from_status="identity_verified",
                to_status="in_progress",
                actor_id=principal.user_id,
                actor_kind=principal.kind,
                action="start",
                metadata_json={"kind": req.kind},
                occurred_at=now,
            )
        )
        emit_privacy_event(
            session,
            tenant_id=principal.tenant_id,
            actor_id=principal.user_id,
            actor_kind=principal.kind,
            action="privacy.request.start",
            resource_kind="privacy_request",
            resource_id=req.id,
            correlation_id=principal.correlation_id,
            audit_metadata={
                "from_status": "identity_verified",
                "to_status": req.status,
                "kind": req.kind,
            },
        )
        return _request_view(req)


def complete_privacy_request(
    ctx: PlatformContext,
    principal: Principal,
    *,
    request_id: uuid.UUID,
    outcome: str,
    fulfilment_evidence_ref: str,
    fulfilment_scope_json: dict[str, Any],
    outcome_reason: str | None = None,
    reason_code: str | None = None,
    hold_port: LegalHoldPort | None = None,
) -> dict[str, Any]:
    _check_perm(ctx, principal, "privacy.request.manage")
    if principal.kind != "human":
        raise Forbidden("Human principal required to complete a DSAR")
    if outcome not in ("fulfilled", "partially_fulfilled"):
        raise ValidationFailed("complete outcome must be 'fulfilled' or 'partially_fulfilled'")
    if reason_code is not None and reason_code not in VALID_REASON_CODES:
        raise ValidationFailed(f"Unsupported reason_code: {reason_code}")

    clean_reason = _optional_text(outcome_reason, "outcome_reason")
    if outcome == "partially_fulfilled" and not clean_reason:
        raise ValidationFailed("partially_fulfilled outcome requires outcome_reason")

    clean_scope = validate_fulfilment_scope(fulfilment_scope_json)
    active_hold_port = hold_port or SqlAlchemyLegalHoldPort()
    now = _now_utc()

    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        # Canonical lock order: advisory lock -> (2) legal_hold -> (4) privacy_request.
        acquire_privacy_advisory_lock(session, principal.tenant_id)

        meta_row = session.execute(
            select(PrivacyRequest.kind, PrivacyRequest.subject_ref).where(
                PrivacyRequest.tenant_id == principal.tenant_id,
                PrivacyRequest.id == request_id,
            )
        ).one_or_none()
        if meta_row is None:
            raise NotFound("Privacy request not found")

        req_kind, req_subject_ref = meta_row
        blocking_hold_ids: list[str] = []
        if req_kind == "erasure":
            blocking_hold_ids = _check_dsar_holds(
                session, active_hold_port, principal.tenant_id, req_subject_ref
            )

        req = session.execute(
            select(PrivacyRequest)
            .where(
                PrivacyRequest.tenant_id == principal.tenant_id,
                PrivacyRequest.id == request_id,
            )
            .with_for_update()
        ).scalar_one_or_none()
        if req is None:
            raise NotFound("Privacy request not found")
        if req.status != "in_progress":
            raise Conflict(f"Cannot complete DSAR in status '{req.status}'")

        verified_ref, ev_kind, verified_ref_id = _verify_fulfilment_evidence_ref(
            ctx,
            session,
            tenant_id=principal.tenant_id,
            request_id=req.id,
            evidence_ref=fulfilment_evidence_ref,
        )

        if req.kind == "erasure" and blocking_hold_ids:
            if outcome == "fulfilled":
                raise Conflict("Active legal hold blocks full erasure fulfilment")
            req.legal_hold_blocked = True
            req.blocking_hold_ids = blocking_hold_ids
            req.reason_code = "LEGAL_HOLD_ACTIVE"
        else:
            if reason_code == "LEGAL_HOLD_ACTIVE":
                raise ValidationFailed(
                    "LEGAL_HOLD_ACTIVE requires an active legal hold on an erasure request"
                )
            req.legal_hold_blocked = False
            req.blocking_hold_ids = []
            req.reason_code = reason_code

        clean_scope["blocking_hold_ids"] = list(req.blocking_hold_ids)
        req.fulfilment_scope_json = clean_scope
        req.fulfilment_evidence_ref = verified_ref
        req.outcome_reason = clean_reason
        req.status = outcome
        req.updated_at = now

        session.add(
            PrivacyRequestEvent(
                tenant_id=principal.tenant_id,
                request_id=req.id,
                from_status="in_progress",
                to_status=outcome,
                actor_id=principal.user_id,
                actor_kind=principal.kind,
                action="complete",
                reason_code=req.reason_code,
                reason=clean_reason,
                evidence_ref=verified_ref,
                metadata_json={
                    "evidence_kind": ev_kind,
                    "verified_ref_id": verified_ref_id,
                    "mode": "manual_documented",
                    "legal_hold_blocked": req.legal_hold_blocked,
                    "blocking_hold_ids": list(req.blocking_hold_ids),
                },
                occurred_at=now,
            )
        )
        emit_privacy_event(
            session,
            tenant_id=principal.tenant_id,
            actor_id=principal.user_id,
            actor_kind=principal.kind,
            action="privacy.request.complete",
            resource_kind="privacy_request",
            resource_id=req.id,
            correlation_id=principal.correlation_id,
            audit_metadata={
                "from_status": "in_progress",
                "to_status": outcome,
                "kind": req.kind,
                "outcome": outcome,
                "legal_hold_blocked": req.legal_hold_blocked,
                "blocking_hold_ids": list(req.blocking_hold_ids),
                "evidence_kind": ev_kind,
                "verified_ref_id": verified_ref_id,
                "mode": "manual_documented",
            },
            outbox_type=PRIVACY_REQUEST_FULFILLED,
            outbox_payload=request_fulfilled_payload(
                request_id=req.id, kind=req.kind, outcome=outcome
            ),
        )
        return _request_view(req)


def reject_privacy_request(
    ctx: PlatformContext,
    principal: Principal,
    *,
    request_id: uuid.UUID,
    reason_code: str,
    outcome_reason: str,
    hold_port: LegalHoldPort | None = None,
) -> dict[str, Any]:
    _check_perm(ctx, principal, "privacy.request.manage")
    if principal.kind != "human":
        raise Forbidden("Human principal required to reject a DSAR")
    if reason_code not in VALID_REASON_CODES:
        raise ValidationFailed(f"Unsupported reason_code: {reason_code}")
    clean_reason = _require_non_empty(outcome_reason, "outcome_reason")

    active_hold_port = hold_port or SqlAlchemyLegalHoldPort()
    now = _now_utc()

    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        acquire_privacy_advisory_lock(session, principal.tenant_id)

        meta_row = session.execute(
            select(PrivacyRequest.kind, PrivacyRequest.subject_ref).where(
                PrivacyRequest.tenant_id == principal.tenant_id,
                PrivacyRequest.id == request_id,
            )
        ).one_or_none()
        if meta_row is None:
            raise NotFound("Privacy request not found")

        req_kind, req_subject_ref = meta_row
        blocking_hold_ids: list[str] = []
        if reason_code == "LEGAL_HOLD_ACTIVE":
            if req_kind != "erasure":
                raise ValidationFailed(
                    "LEGAL_HOLD_ACTIVE rejection is only valid for erasure DSARs"
                )
            blocking_hold_ids = _check_dsar_holds(
                session, active_hold_port, principal.tenant_id, req_subject_ref
            )
            if not blocking_hold_ids:
                raise Conflict("No active legal hold blocks this erasure request")

        req = session.execute(
            select(PrivacyRequest)
            .where(
                PrivacyRequest.tenant_id == principal.tenant_id,
                PrivacyRequest.id == request_id,
            )
            .with_for_update()
        ).scalar_one_or_none()
        if req is None:
            raise NotFound("Privacy request not found")
        if req.status not in ("received", "in_progress"):
            raise Conflict(f"Cannot reject DSAR in status '{req.status}'")

        from_status = req.status
        req.status = "rejected"
        req.reason_code = reason_code
        req.outcome_reason = clean_reason
        if reason_code == "LEGAL_HOLD_ACTIVE":
            req.legal_hold_blocked = True
            req.blocking_hold_ids = blocking_hold_ids
        else:
            req.legal_hold_blocked = False
            req.blocking_hold_ids = []
        req.updated_at = now

        session.add(
            PrivacyRequestEvent(
                tenant_id=principal.tenant_id,
                request_id=req.id,
                from_status=from_status,
                to_status="rejected",
                actor_id=principal.user_id,
                actor_kind=principal.kind,
                action="reject",
                reason_code=reason_code,
                reason=clean_reason,
                metadata_json={
                    "legal_hold_blocked": req.legal_hold_blocked,
                    "blocking_hold_ids": list(req.blocking_hold_ids),
                },
                occurred_at=now,
            )
        )
        emit_privacy_event(
            session,
            tenant_id=principal.tenant_id,
            actor_id=principal.user_id,
            actor_kind=principal.kind,
            action="privacy.request.reject",
            resource_kind="privacy_request",
            resource_id=req.id,
            correlation_id=principal.correlation_id,
            audit_metadata={
                "from_status": from_status,
                "to_status": "rejected",
                "kind": req.kind,
                "reason_code": reason_code,
                "legal_hold_blocked": req.legal_hold_blocked,
                "blocking_hold_ids": list(req.blocking_hold_ids),
            },
            outbox_type=PRIVACY_REQUEST_REJECTED,
            outbox_payload=request_rejected_payload(
                request_id=req.id, kind=req.kind, reason_code=reason_code
            ),
        )
        return _request_view(req)


def close_privacy_request(
    ctx: PlatformContext,
    principal: Principal,
    *,
    request_id: uuid.UUID,
) -> dict[str, Any]:
    _check_perm(ctx, principal, "privacy.request.manage")
    if principal.kind != "human":
        raise Forbidden("Human principal required to close a DSAR")

    now = _now_utc()
    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        req = session.execute(
            select(PrivacyRequest)
            .where(
                PrivacyRequest.tenant_id == principal.tenant_id,
                PrivacyRequest.id == request_id,
            )
            .with_for_update()
        ).scalar_one_or_none()
        if req is None:
            raise NotFound("Privacy request not found")
        if req.status not in _TERMINAL_OUTCOMES:
            raise Conflict(f"Cannot close DSAR in status '{req.status}'")

        latest_terminal = session.execute(
            select(PrivacyRequestEvent)
            .where(
                PrivacyRequestEvent.tenant_id == principal.tenant_id,
                PrivacyRequestEvent.request_id == req.id,
                PrivacyRequestEvent.to_status.in_(_TERMINAL_OUTCOMES),
            )
            .order_by(PrivacyRequestEvent.occurred_at.desc(), PrivacyRequestEvent.id.desc())
            .limit(1)
        ).scalar_one_or_none()
        if latest_terminal is None or latest_terminal.to_status != req.status:
            raise Conflict("DSAR status does not match latest terminal transition event")

        from_status = req.status
        req.closed_outcome = from_status
        req.status = "closed"
        req.closed_at = now
        req.updated_at = now

        session.add(
            PrivacyRequestEvent(
                tenant_id=principal.tenant_id,
                request_id=req.id,
                from_status=from_status,
                to_status="closed",
                actor_id=principal.user_id,
                actor_kind=principal.kind,
                action="close",
                metadata_json={
                    "closed_outcome": req.closed_outcome,
                    "legal_hold_blocked": req.legal_hold_blocked,
                    "blocking_hold_ids": list(req.blocking_hold_ids),
                },
                occurred_at=now,
            )
        )
        emit_privacy_event(
            session,
            tenant_id=principal.tenant_id,
            actor_id=principal.user_id,
            actor_kind=principal.kind,
            action="privacy.request.close",
            resource_kind="privacy_request",
            resource_id=req.id,
            correlation_id=principal.correlation_id,
            audit_metadata={
                "from_status": from_status,
                "to_status": "closed",
                "kind": req.kind,
                "outcome": req.closed_outcome,
                "legal_hold_blocked": req.legal_hold_blocked,
            },
        )
        return _request_view(req)


def get_privacy_request(
    ctx: PlatformContext,
    principal: Principal,
    *,
    request_id: uuid.UUID,
) -> dict[str, Any]:
    _check_perm(ctx, principal, "privacy.read")
    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        req = session.execute(
            select(PrivacyRequest).where(
                PrivacyRequest.tenant_id == principal.tenant_id,
                PrivacyRequest.id == request_id,
            )
        ).scalar_one_or_none()
        if req is None:
            raise NotFound("Privacy request not found")
        events = list(
            session.execute(
                select(PrivacyRequestEvent)
                .where(
                    PrivacyRequestEvent.tenant_id == principal.tenant_id,
                    PrivacyRequestEvent.request_id == req.id,
                )
                .order_by(PrivacyRequestEvent.occurred_at.asc(), PrivacyRequestEvent.id.asc())
            ).scalars()
        )
        view = _request_view(req)
        view["events"] = [_request_event_view(ev) for ev in events]
        return view


def list_privacy_requests(
    ctx: PlatformContext,
    principal: Principal,
    *,
    status: str | None = None,
    kind: str | None = None,
    limit: int = DEFAULT_PAGE_LIMIT,
    offset: int = 0,
) -> list[dict[str, Any]]:
    _check_perm(ctx, principal, "privacy.read")
    if limit < 1 or limit > MAX_PAGE_LIMIT:
        raise ValidationFailed(f"limit must be between 1 and {MAX_PAGE_LIMIT}")
    if offset < 0:
        raise ValidationFailed("offset must be >= 0")
    if status is not None and status not in VALID_STATUSES:
        raise ValidationFailed(f"Unsupported DSAR status filter: {status}")
    if kind is not None and kind not in VALID_KINDS:
        raise ValidationFailed(f"Unsupported DSAR kind filter: {kind}")

    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        stmt = select(PrivacyRequest).where(PrivacyRequest.tenant_id == principal.tenant_id)
        if status is not None:
            stmt = stmt.where(PrivacyRequest.status == status)
        if kind is not None:
            stmt = stmt.where(PrivacyRequest.kind == kind)
        rows = list(
            session.execute(
                stmt.order_by(PrivacyRequest.created_at.desc(), PrivacyRequest.id.asc())
                .limit(limit)
                .offset(offset)
            ).scalars()
        )
        return [_request_view(row) for row in rows]
