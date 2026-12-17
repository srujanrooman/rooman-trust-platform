"""Privacy incident (breach) register with a notification-deadline clock.

Whether a regulator or data subjects must be told is a legal judgement: it is only ever
recorded by a human holding ``privacy.decision.sign``; the system tracks the clock and
the audit trail but never decides or sends anything.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from trust.modules.privacy_compliance.depth_models import PrivacyIncident
from trust.modules.privacy_compliance.models import ProcessingRecord
from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed

SEVERITIES = ("low", "medium", "high", "critical")
DEFAULT_WINDOW_HOURS = 72
OPEN_CLOCK = ("reported", "assessing", "notification_required")


def _now() -> datetime:
    return datetime.now(UTC)


def _guard(p: Principal, permission: str) -> None:
    if p.user_kind == "external":
        raise Forbidden("External users cannot access privacy resources")
    authorize(p, permission)


def _audit(s: Session, p: Principal, action: str, rid: uuid.UUID, meta: dict[str, Any]) -> None:
    record_tenant_event(
        s,
        tenant_id=p.tenant_id,
        actor_id=p.user_id,
        actor_kind=p.kind,
        action=action,
        resource_kind="privacy_incident",
        resource_id=rid,
        outcome="success",
        correlation_id=p.correlation_id,
        metadata=meta,
    )


def _view(i: PrivacyIncident, now: datetime | None = None) -> dict[str, Any]:
    now = now or _now()
    remaining = (i.notification_deadline - now).total_seconds() / 3600
    return {
        "id": str(i.id),
        "title": i.title,
        "description": i.description,
        "severity": i.severity,
        "status": i.status,
        "detected_at": i.detected_at.isoformat(),
        "notification_deadline": i.notification_deadline.isoformat(),
        "hours_remaining": round(remaining, 1) if i.status in OPEN_CLOCK else None,
        "overdue": i.status in OPEN_CLOCK and remaining < 0,
        "late_notification": bool(i.notified_at and i.notified_at > i.notification_deadline),
        "affected_subjects_estimate": i.affected_subjects_estimate,
        "data_categories": list(i.data_categories or []),
        "processing_record_id": str(i.processing_record_id) if i.processing_record_id else None,
        "decision_by": str(i.decision_by) if i.decision_by else None,
        "decision_at": i.decision_at.isoformat() if i.decision_at else None,
        "decision_reason": i.decision_reason,
        "notified_at": i.notified_at.isoformat() if i.notified_at else None,
        "notification_ref": i.notification_ref,
        "closed_at": i.closed_at.isoformat() if i.closed_at else None,
        "reported_by": str(i.reported_by),
        "created_at": i.created_at.isoformat() if i.created_at else None,
    }


def _categories(value: list[str] | None) -> list[str]:
    cleaned = [str(v).strip()[:80] for v in (value or []) if str(v).strip()]
    if len(cleaned) > 30:
        raise ValidationFailed("at most 30 data categories")
    return cleaned


def _load(
    s: Session, p: Principal, incident_id: uuid.UUID, *, lock: bool = False
) -> PrivacyIncident:
    stmt = select(PrivacyIncident).where(
        PrivacyIncident.id == incident_id, PrivacyIncident.tenant_id == p.tenant_id
    )
    row = s.scalar(stmt.with_for_update() if lock else stmt)
    if row is None:
        raise NotFound("incident not found")
    return row


def report_incident(
    ctx: PlatformContext,
    p: Principal,
    *,
    title: str,
    description: str,
    severity: str,
    detected_at: datetime | None = None,
    affected_subjects_estimate: int | None = None,
    data_categories: list[str] | None = None,
    processing_record_id: uuid.UUID | None = None,
    window_hours: int = DEFAULT_WINDOW_HOURS,
) -> dict[str, Any]:
    _guard(p, "privacy.incident.manage")
    title, description = title.strip(), description.strip()
    if not title or len(title) > 200 or not description:
        raise ValidationFailed("title (max 200) and description are required")
    if severity not in SEVERITIES:
        raise ValidationFailed(f"severity must be one of {', '.join(SEVERITIES)}")
    if affected_subjects_estimate is not None and affected_subjects_estimate < 0:
        raise ValidationFailed("affected_subjects_estimate cannot be negative")
    if not 1 <= window_hours <= 720:
        raise ValidationFailed("window_hours must be between 1 and 720")
    now = _now()
    detected = detected_at or now
    if detected.tzinfo is None:
        detected = detected.replace(tzinfo=UTC)
    if detected > now + timedelta(minutes=5):
        raise ValidationFailed("detected_at cannot be in the future")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        if processing_record_id is not None:
            ok = s.scalar(
                select(ProcessingRecord.id).where(
                    ProcessingRecord.id == processing_record_id,
                    ProcessingRecord.tenant_id == p.tenant_id,
                )
            )
            if ok is None:
                raise NotFound("processing record not found")
        row = PrivacyIncident(
            tenant_id=p.tenant_id,
            title=title,
            description=description,
            severity=severity,
            status="reported",
            detected_at=detected,
            notification_deadline=detected + timedelta(hours=window_hours),
            affected_subjects_estimate=affected_subjects_estimate,
            data_categories=_categories(data_categories),
            processing_record_id=processing_record_id,
            reported_by=p.user_id,
            created_at=now,
            updated_at=now,
        )
        s.add(row)
        s.flush()
        _audit(s, p, "privacy.incident.reported", row.id, {"severity": severity})
        return _view(row, now)


def assess_incident(
    ctx: PlatformContext,
    p: Principal,
    incident_id: uuid.UUID,
    *,
    severity: str | None = None,
    affected_subjects_estimate: int | None = None,
    data_categories: list[str] | None = None,
) -> dict[str, Any]:
    _guard(p, "privacy.incident.manage")
    if severity is not None and severity not in SEVERITIES:
        raise ValidationFailed(f"severity must be one of {', '.join(SEVERITIES)}")
    if affected_subjects_estimate is not None and affected_subjects_estimate < 0:
        raise ValidationFailed("affected_subjects_estimate cannot be negative")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        row = _load(s, p, incident_id, lock=True)
        if row.status not in ("reported", "assessing"):
            raise Conflict(f"incident is {row.status} and can no longer be assessed")
        if severity:
            row.severity = severity
        if affected_subjects_estimate is not None:
            row.affected_subjects_estimate = affected_subjects_estimate
        if data_categories is not None:
            row.data_categories = _categories(data_categories)
        row.status = "assessing"
        row.updated_at = _now()
        _audit(s, p, "privacy.incident.assessed", row.id, {"severity": row.severity})
        return _view(row)


def decide_notification(
    ctx: PlatformContext,
    p: Principal,
    incident_id: uuid.UUID,
    *,
    notification_required: bool,
    reason: str,
) -> dict[str, Any]:
    _guard(p, "privacy.decision.sign")  # human only
    if not reason.strip():
        raise ValidationFailed("a reason is required for the notification decision")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        row = _load(s, p, incident_id, lock=True)
        if row.status != "assessing":
            raise Conflict("assess the incident before deciding on notification")
        row.status = (
            "notification_required" if notification_required else "no_notification_required"
        )
        row.decision_by, row.decision_at = p.user_id, _now()
        row.decision_reason = reason.strip()[:1000]
        row.updated_at = _now()
        _audit(s, p, "privacy.incident.decided", row.id, {"outcome": row.status})
        return _view(row)


def mark_notified(
    ctx: PlatformContext,
    p: Principal,
    incident_id: uuid.UUID,
    *,
    notified_at: datetime,
    reference: str,
) -> dict[str, Any]:
    _guard(p, "privacy.decision.sign")
    if not reference.strip():
        raise ValidationFailed("a notification reference is required")
    if notified_at.tzinfo is None:
        notified_at = notified_at.replace(tzinfo=UTC)
    if notified_at > _now() + timedelta(minutes=5):
        raise ValidationFailed("notified_at cannot be in the future")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        row = _load(s, p, incident_id, lock=True)
        if row.status != "notification_required":
            raise Conflict(
                "only an incident decided as notification_required can be marked notified"
            )
        row.status = "notified"
        row.notified_at = notified_at
        row.notification_ref = reference.strip()[:300]
        row.updated_at = _now()
        _audit(
            s,
            p,
            "privacy.incident.notified",
            row.id,
            {"late": notified_at > row.notification_deadline},
        )
        return _view(row)


def close_incident(ctx: PlatformContext, p: Principal, incident_id: uuid.UUID) -> dict[str, Any]:
    _guard(p, "privacy.incident.manage")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        row = _load(s, p, incident_id, lock=True)
        if row.status not in ("notified", "no_notification_required"):
            raise Conflict("an incident can be closed once notified or decided as not notifiable")
        row.status = "closed"
        row.closed_at = row.updated_at = _now()
        _audit(s, p, "privacy.incident.closed", row.id, {})
        return _view(row)


def get_incident(ctx: PlatformContext, p: Principal, incident_id: uuid.UUID) -> dict[str, Any]:
    _guard(p, "privacy.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        return _view(_load(s, p, incident_id))


def list_incidents(
    ctx: PlatformContext, p: Principal, *, status: str | None = None, limit: int = 100
) -> list[dict[str, Any]]:
    _guard(p, "privacy.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        stmt = select(PrivacyIncident).where(PrivacyIncident.tenant_id == p.tenant_id)
        if status:
            stmt = stmt.where(PrivacyIncident.status == status)
        rows = s.scalars(
            stmt.order_by(PrivacyIncident.notification_deadline.asc()).limit(
                min(max(limit, 1), 200)
            )
        )
        now = _now()
        return [_view(r, now) for r in rows]
