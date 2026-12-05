"""Legal Holds service and SqlAlchemyLegalHoldPort implementation (Step 19 Checkpoint 4.3)."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trust.modules.privacy_compliance.events import (
    PRIVACY_LEGAL_HOLD_PLACED,
    PRIVACY_LEGAL_HOLD_RELEASED,
    emit_privacy_event,
    legal_hold_placed_payload,
    legal_hold_released_payload,
)
from trust.modules.privacy_compliance.models import (
    DeletionAssessment,
    LegalHold,
    LegalHoldEvent,
)
from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed
from trust.shared.privacy_ports import (
    LEGAL_HOLD_SCOPE_MODULES,
    OWNER_MODULES,
    LegalHoldPort,
    LegalHoldStatus,
    canonical_privacy_lock_key,
    parse_subject_ref,
)

DEFAULT_PAGE_LIMIT = 100
MAX_PAGE_LIMIT = 200

_NON_TERMINAL_ASSESSMENT_STATUSES = (
    "planned",
    "dry_run_completed",
    "awaiting_owner_consumer",
    "conflict_manual_review",
)

VendorOwnerVerifier = Callable[[Session, uuid.UUID, str, uuid.UUID, uuid.UUID], bool]


def _now_utc() -> datetime:
    return datetime.now(UTC)


def acquire_privacy_advisory_lock(session: Session, tenant_id: uuid.UUID) -> None:
    """Acquire the canonical tenant-scoped advisory transaction lock before hold/retention ops."""
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
        {"lock_key": canonical_privacy_lock_key(tenant_id)},
    )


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
                resource_kind="legal_hold",
                resource_id=None,
                outcome="denied",
                correlation_id=principal.correlation_id,
                metadata={"permission": permission},
            )
        raise


def _require_non_empty(value: str | None, field_name: str, *, max_len: int | None = None) -> str:
    if not isinstance(value, str):
        raise ValidationFailed(f"{field_name} must be a non-empty string")
    trimmed = value.strip()
    if not trimmed:
        raise ValidationFailed(f"{field_name} cannot be blank")
    if max_len is not None and len(trimmed) > max_len:
        raise ValidationFailed(f"{field_name} exceeds maximum length of {max_len}")
    return trimmed


def _validate_hold_scope(
    scope_module: str,
    scope_subject_id: uuid.UUID | None,
    scope_subject_ref: str | None,
) -> tuple[str, uuid.UUID | None, str | None]:
    if scope_module not in LEGAL_HOLD_SCOPE_MODULES:
        raise ValidationFailed(f"Unsupported scope_module: {scope_module}")

    if scope_subject_id is not None and scope_subject_ref is not None:
        raise ValidationFailed("Specify either scope_subject_id or scope_subject_ref, not both")

    if scope_subject_id is not None:
        if not isinstance(scope_subject_id, uuid.UUID):
            raise ValidationFailed("scope_subject_id must be a valid UUID")
        if scope_module == "all":
            raise ValidationFailed("scope_subject_id cannot be used with scope_module='all'")
        return scope_module, scope_subject_id, None

    if scope_subject_ref is not None:
        trimmed_ref = _require_non_empty(scope_subject_ref, "scope_subject_ref", max_len=200)
        prefix, canonical_val = parse_subject_ref(trimmed_ref)
        if prefix in OWNER_MODULES and scope_module != "all" and prefix != scope_module:
            raise ValidationFailed(
                f"scope_subject_ref prefix '{prefix}' does not match scope_module '{scope_module}'"
            )
        normalized_ref = f"{prefix}:{canonical_val}"
        return scope_module, None, normalized_ref

    return scope_module, None, None


def _hold_view(hold: LegalHold) -> dict[str, Any]:
    return {
        "id": str(hold.id),
        "hold_code": hold.hold_code,
        "scope_module": hold.scope_module,
        "scope_subject_id": str(hold.scope_subject_id) if hold.scope_subject_id else None,
        "scope_subject_ref": hold.scope_subject_ref,
        "reason_code": hold.reason_code,
        "reason": hold.reason,
        "status": hold.status,
        "placed_by": str(hold.placed_by),
        "placed_at": hold.placed_at.isoformat(),
        "released_by": str(hold.released_by) if hold.released_by else None,
        "released_at": hold.released_at.isoformat() if hold.released_at else None,
        "release_reason": hold.release_reason,
    }


def _hold_event_view(event: LegalHoldEvent) -> dict[str, Any]:
    return {
        "id": str(event.id),
        "hold_id": str(event.hold_id),
        "event_type": event.event_type,
        "actor_id": str(event.actor_id),
        "actor_kind": event.actor_kind,
        "reason_code": event.reason_code,
        "notes": event.notes,
        "scope_snapshot_json": event.scope_snapshot_json,
        "occurred_at": event.occurred_at.isoformat(),
    }


def _assessment_matches_hold(assessment: DeletionAssessment, hold: LegalHold) -> bool:
    if hold.scope_module != "all" and assessment.scope_module not in ("all", hold.scope_module):
        return False
    if hold.scope_subject_id is not None:
        if assessment.scope_module == "all":
            return assessment.subject_ref == f"{hold.scope_module}:{hold.scope_subject_id}"
        return (
            assessment.subject_id == hold.scope_subject_id
            and assessment.scope_module == hold.scope_module
        )
    if hold.scope_subject_ref is not None:
        return assessment.subject_ref == hold.scope_subject_ref
    return True


def _invalidate_matching_assessments_on_place(
    session: Session, tenant_id: uuid.UUID, hold: LegalHold
) -> int:
    rows = list(
        session.execute(
            select(DeletionAssessment)
            .where(
                DeletionAssessment.tenant_id == tenant_id,
                DeletionAssessment.status.in_(_NON_TERMINAL_ASSESSMENT_STATUSES),
            )
            .order_by(DeletionAssessment.id.asc())
            .with_for_update()
        ).scalars()
    )
    stale_count = 0
    for assessment in rows:
        if _assessment_matches_hold(assessment, hold):
            assessment.status = "stale"
            assessment.stale_reevaluation_required = True
            stale_count += 1
    return stale_count


def _invalidate_matching_assessments_on_release(
    session: Session, tenant_id: uuid.UUID, hold: LegalHold
) -> int:
    hold_id_str = str(hold.id)
    rows = list(
        session.execute(
            select(DeletionAssessment)
            .where(
                DeletionAssessment.tenant_id == tenant_id,
                DeletionAssessment.status.in_(
                    ("blocked_by_hold", *_NON_TERMINAL_ASSESSMENT_STATUSES)
                ),
            )
            .order_by(DeletionAssessment.id.asc())
            .with_for_update()
        ).scalars()
    )
    stale_count = 0
    for assessment in rows:
        if hold_id_str in (assessment.blocking_hold_ids or []) or (
            assessment.status == "blocked_by_hold" and _assessment_matches_hold(assessment, hold)
        ):
            assessment.status = "stale"
            assessment.stale_reevaluation_required = True
            stale_count += 1
    return stale_count


class SqlAlchemyLegalHoldPort(LegalHoldPort):
    """PostgreSQL/SQLAlchemy implementation of LegalHoldPort (SDD §2)."""

    def __init__(self, *, vendor_owner_verifier: VendorOwnerVerifier | None = None) -> None:
        self._vendor_owner_verifier = vendor_owner_verifier

    def has_active_hold(
        self,
        session: Session,
        tenant_id: uuid.UUID,
        *,
        subject_module: str,
        subject_id: uuid.UUID | None = None,
        subject_ref: str | None = None,
    ) -> LegalHoldStatus:
        if not isinstance(tenant_id, uuid.UUID):
            raise ValidationFailed("tenant_id must be a valid UUID")

        current_tenant = session.execute(
            text("SELECT NULLIF(current_setting('app.tenant_id', true), '')")
        ).scalar_one_or_none()
        if current_tenant != str(tenant_id):
            raise ValidationFailed("tenant_session app.tenant_id does not match tenant_id")

        if subject_module not in OWNER_MODULES:
            raise ValidationFailed(
                f"subject_module must be one of {sorted(OWNER_MODULES)}, got '{subject_module}'"
            )

        if subject_id is None and subject_ref is None:
            raise ValidationFailed("At least one of subject_id or subject_ref is required")

        if subject_id is not None and not isinstance(subject_id, uuid.UUID):
            raise ValidationFailed("subject_id must be a valid UUID")

        normalized_ref: str | None = None
        if subject_ref is not None:
            prefix, ref_val = parse_subject_ref(subject_ref)
            if prefix in OWNER_MODULES and prefix != subject_module:
                raise ValidationFailed(
                    f"subject_ref module '{prefix}' does not match subject_module '{subject_module}'"
                )
            normalized_ref = f"{prefix}:{ref_val}"

            if subject_id is not None:
                if prefix in OWNER_MODULES:
                    if uuid.UUID(ref_val) != subject_id:
                        raise ValidationFailed(
                            "subject_id does not match module-qualified subject_ref UUID"
                        )
                elif prefix == "vendor":
                    vendor_uuid = uuid.UUID(ref_val)
                    if subject_module == "vendors":
                        if subject_id != vendor_uuid:
                            raise ValidationFailed(
                                "subject_id does not match vendor:<uuid> subject_ref"
                            )
                    elif subject_module in ("contracts", "forms"):
                        if self._vendor_owner_verifier is None or not self._vendor_owner_verifier(
                            session, tenant_id, subject_module, subject_id, vendor_uuid
                        ):
                            raise ValidationFailed(
                                f"Unable to verify vendor:{vendor_uuid} ownership for {subject_module}:{subject_id}"
                            )
                    else:
                        raise ValidationFailed(
                            "vendor:<uuid> with subject_id is unsupported for documents"
                        )
                elif prefix == "subject":
                    raise ValidationFailed(
                        "subject:<opaque_ref> combined with subject_id is unsupported"
                    )

        predicates = [
            and_(
                LegalHold.scope_module == "all",
                LegalHold.scope_subject_id.is_(None),
                LegalHold.scope_subject_ref.is_(None),
            ),
            and_(
                LegalHold.scope_module == subject_module,
                LegalHold.scope_subject_id.is_(None),
                LegalHold.scope_subject_ref.is_(None),
            ),
        ]
        if subject_id is not None:
            predicates.append(
                and_(
                    LegalHold.scope_module == subject_module,
                    LegalHold.scope_subject_id == subject_id,
                    LegalHold.scope_subject_ref.is_(None),
                )
            )
        if normalized_ref is not None:
            predicates.append(
                and_(
                    LegalHold.scope_module.in_(("all", subject_module)),
                    LegalHold.scope_subject_id.is_(None),
                    LegalHold.scope_subject_ref == normalized_ref,
                )
            )

        rows = list(
            session.execute(
                select(LegalHold)
                .where(
                    LegalHold.tenant_id == tenant_id,
                    LegalHold.status == "active",
                    or_(*predicates),
                )
                .order_by(LegalHold.id.asc())
                .with_for_update()
            ).scalars()
        )
        return LegalHoldStatus(
            blocked=bool(rows),
            hold_ids=tuple(row.id for row in rows),
            reason_codes=tuple(dict.fromkeys(row.reason_code for row in rows)),
        )


def place_legal_hold(
    ctx: PlatformContext,
    principal: Principal,
    *,
    hold_code: str,
    scope_module: str,
    reason_code: str,
    reason: str,
    scope_subject_id: uuid.UUID | None = None,
    scope_subject_ref: str | None = None,
    notes: str | None = None,
) -> dict[str, Any]:
    _check_perm(ctx, principal, "privacy.hold.manage")
    clean_code = _require_non_empty(hold_code, "hold_code", max_len=80)
    clean_reason_code = _require_non_empty(reason_code, "reason_code", max_len=60)
    clean_reason = _require_non_empty(reason, "reason")
    clean_notes = notes.strip() if isinstance(notes, str) and notes.strip() else None
    norm_module, norm_subject_id, norm_subject_ref = _validate_hold_scope(
        scope_module, scope_subject_id, scope_subject_ref
    )

    now = _now_utc()
    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        acquire_privacy_advisory_lock(session, principal.tenant_id)

        existing = session.execute(
            select(LegalHold.id).where(
                LegalHold.tenant_id == principal.tenant_id,
                LegalHold.hold_code == clean_code,
            )
        ).scalar_one_or_none()
        if existing is not None:
            raise Conflict(f"Legal hold code '{clean_code}' already exists")

        hold = LegalHold(
            tenant_id=principal.tenant_id,
            hold_code=clean_code,
            scope_module=norm_module,
            scope_subject_id=norm_subject_id,
            scope_subject_ref=norm_subject_ref,
            reason_code=clean_reason_code,
            reason=clean_reason,
            status="active",
            placed_by=principal.user_id,
            placed_at=now,
        )
        session.add(hold)
        try:
            session.flush()
        except IntegrityError as exc:
            raise Conflict(f"Legal hold code '{clean_code}' already exists") from exc

        session.add(
            LegalHoldEvent(
                tenant_id=principal.tenant_id,
                hold_id=hold.id,
                event_type="placed",
                actor_id=principal.user_id,
                actor_kind=principal.kind,
                reason_code=clean_reason_code,
                notes=clean_notes,
                scope_snapshot_json={
                    "scope_module": hold.scope_module,
                    "scope_subject_id": str(hold.scope_subject_id)
                    if hold.scope_subject_id
                    else None,
                    "scope_subject_ref": hold.scope_subject_ref,
                },
                occurred_at=now,
            )
        )
        stale_count = _invalidate_matching_assessments_on_place(session, principal.tenant_id, hold)
        emit_privacy_event(
            session,
            tenant_id=principal.tenant_id,
            actor_id=principal.user_id,
            actor_kind=principal.kind,
            action="privacy.legal_hold.place",
            resource_kind="legal_hold",
            resource_id=hold.id,
            correlation_id=principal.correlation_id,
            audit_metadata={
                "scope_module": hold.scope_module,
                "reason_code": hold.reason_code,
                "status": hold.status,
                "stale_count": stale_count,
            },
            outbox_type=PRIVACY_LEGAL_HOLD_PLACED,
            outbox_payload=legal_hold_placed_payload(
                hold_id=hold.id,
                scope_module=hold.scope_module,
                reason_code=hold.reason_code,
            ),
        )
        return _hold_view(hold)


def release_legal_hold(
    ctx: PlatformContext,
    principal: Principal,
    *,
    hold_id: uuid.UUID,
    release_reason: str,
    notes: str | None = None,
) -> dict[str, Any]:
    _check_perm(ctx, principal, "privacy.hold.manage")
    if principal.kind != "human":
        raise Forbidden("Human principal required to release a legal hold")
    clean_release_reason = _require_non_empty(release_reason, "release_reason")
    clean_notes = notes.strip() if isinstance(notes, str) and notes.strip() else None

    now = _now_utc()
    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        acquire_privacy_advisory_lock(session, principal.tenant_id)

        hold = session.execute(
            select(LegalHold)
            .where(LegalHold.tenant_id == principal.tenant_id, LegalHold.id == hold_id)
            .with_for_update()
        ).scalar_one_or_none()
        if hold is None:
            raise NotFound("Legal hold not found")
        if hold.status != "active":
            raise Conflict("Legal hold is already released")

        hold.status = "released"
        hold.released_by = principal.user_id
        hold.released_at = now
        hold.release_reason = clean_release_reason

        session.add(
            LegalHoldEvent(
                tenant_id=principal.tenant_id,
                hold_id=hold.id,
                event_type="released",
                actor_id=principal.user_id,
                actor_kind=principal.kind,
                reason_code=hold.reason_code,
                notes=clean_notes,
                scope_snapshot_json={
                    "scope_module": hold.scope_module,
                    "scope_subject_id": str(hold.scope_subject_id)
                    if hold.scope_subject_id
                    else None,
                    "scope_subject_ref": hold.scope_subject_ref,
                },
                occurred_at=now,
            )
        )
        stale_count = _invalidate_matching_assessments_on_release(
            session, principal.tenant_id, hold
        )
        emit_privacy_event(
            session,
            tenant_id=principal.tenant_id,
            actor_id=principal.user_id,
            actor_kind=principal.kind,
            action="privacy.legal_hold.release",
            resource_kind="legal_hold",
            resource_id=hold.id,
            correlation_id=principal.correlation_id,
            audit_metadata={
                "scope_module": hold.scope_module,
                "reason_code": hold.reason_code,
                "status": hold.status,
                "stale_count": stale_count,
            },
            outbox_type=PRIVACY_LEGAL_HOLD_RELEASED,
            outbox_payload=legal_hold_released_payload(
                hold_id=hold.id,
                scope_module=hold.scope_module,
            ),
        )
        return _hold_view(hold)


def get_legal_hold(
    ctx: PlatformContext,
    principal: Principal,
    *,
    hold_id: uuid.UUID,
) -> dict[str, Any]:
    _check_perm(ctx, principal, "privacy.read")
    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        hold = session.execute(
            select(LegalHold).where(
                LegalHold.tenant_id == principal.tenant_id,
                LegalHold.id == hold_id,
            )
        ).scalar_one_or_none()
        if hold is None:
            raise NotFound("Legal hold not found")
        events = list(
            session.execute(
                select(LegalHoldEvent)
                .where(
                    LegalHoldEvent.tenant_id == principal.tenant_id,
                    LegalHoldEvent.hold_id == hold.id,
                )
                .order_by(LegalHoldEvent.occurred_at.asc(), LegalHoldEvent.id.asc())
            ).scalars()
        )
        view = _hold_view(hold)
        view["events"] = [_hold_event_view(ev) for ev in events]
        return view


def list_legal_holds(
    ctx: PlatformContext,
    principal: Principal,
    *,
    status: str | None = None,
    scope_module: str | None = None,
    limit: int = DEFAULT_PAGE_LIMIT,
    offset: int = 0,
) -> list[dict[str, Any]]:
    _check_perm(ctx, principal, "privacy.read")
    if limit < 1 or limit > MAX_PAGE_LIMIT:
        raise ValidationFailed(f"limit must be between 1 and {MAX_PAGE_LIMIT}")
    if offset < 0:
        raise ValidationFailed("offset must be >= 0")
    if status is not None and status not in ("active", "released"):
        raise ValidationFailed(f"Unsupported legal hold status filter: {status}")
    if scope_module is not None and scope_module not in LEGAL_HOLD_SCOPE_MODULES:
        raise ValidationFailed(f"Unsupported scope_module filter: {scope_module}")

    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        stmt = select(LegalHold).where(LegalHold.tenant_id == principal.tenant_id)
        if status is not None:
            stmt = stmt.where(LegalHold.status == status)
        if scope_module is not None:
            stmt = stmt.where(LegalHold.scope_module == scope_module)
        rows = list(
            session.execute(
                stmt.order_by(LegalHold.placed_at.desc(), LegalHold.id.asc())
                .limit(limit)
                .offset(offset)
            ).scalars()
        )
        return [_hold_view(row) for row in rows]
