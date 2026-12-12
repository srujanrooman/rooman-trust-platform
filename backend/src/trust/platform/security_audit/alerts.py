"""Rooman Mail security alert preferences, deduplication, branded templates, and retries."""

from __future__ import annotations

import hashlib
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.platform.identity.mailer import Email
from trust.platform.security_audit.models import (
    SecurityAlertPreference,
    SecurityEvent,
    SecurityNotificationDelivery,
)
from trust.platform.security_audit.redaction import redact_dict
from trust.shared.db import tenant_session
from trust.shared.errors import NotFound, ValidationFailed

log = logging.getLogger("trust.security_audit.alerts")

SEVERITY_RANK = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}

ALERT_TYPES = (
    "suspicious_reveal",
    "failed_auth_mfa",
    "policy_violation",
    "breached_or_weak_credential",
    "rotation_failure",
    "emergency_break_glass",
    "scim_token_lifecycle",
    "directory_sync_failure",
    "permission_change",
    "unusual_sharing",
)


def _now() -> datetime:
    return datetime.now(UTC)


def classify_alert_type(event: SecurityEvent) -> str | None:
    act = event.action.lower()
    if "break_glass" in act or "recovery_grant" in act:
        return "emergency_break_glass"
    if "scim.token" in act:
        return "scim_token_lifecycle"
    if "directory.sync.failed" in act or (event.category == "directory" and event.outcome != "ok"):
        return "directory_sync_failure"
    if ("mfa" in act or "login" in act or "step_up" in act) and event.outcome != "ok":
        return "failed_auth_mfa"
    if "policy" in act and event.outcome != "ok":
        return "policy_violation"
    if "breach" in act or "weak" in act:
        return "breached_or_weak_credential"
    if "rotat" in act and event.outcome != "ok":
        return "rotation_failure"
    if "reveal" in act and (event.severity in ("high", "critical") or event.outcome != "ok"):
        return "suspicious_reveal"
    if "group" in act or "role" in act or "permission" in act:
        return "permission_change"
    if "share" in act or "grant" in act:
        return "unusual_sharing"
    return None


def _render_branded_email(event: SecurityEvent, alert_type: str) -> tuple[str, str]:
    safe_meta = redact_dict(event.event_metadata)
    subject = f"[Rooman Trust Security · {event.severity.upper()}] {alert_type}: {event.action}"
    body = (
        "Rooman Trust Enterprise Security Alert\n"
        "=====================================\n"
        f"Alert Type:     {alert_type}\n"
        f"Severity:       {event.severity.upper()}\n"
        f"Action:         {event.action}\n"
        f"Category:       {event.category}\n"
        f"Resource:       {event.resource_kind} ({event.resource_id or 'n/a'})\n"
        f"Outcome:        {event.outcome}\n"
        f"Occurred At:    {event.occurred_at.isoformat()}\n"
        f"Correlation ID: {event.correlation_id}\n"
        f"Details:        {safe_meta}\n\n"
        "Review this event in Rooman Trust -> Security Dashboard.\n"
        "— Rooman Trust Security Operations\n"
    )
    return subject, body


def list_alert_preferences(ctx: PlatformContext, p: Principal) -> dict[str, Any]:
    authorize(p, "audit.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        rows = s.scalars(
            select(SecurityAlertPreference).order_by(SecurityAlertPreference.alert_type.asc())
        ).all()
        return {"items": [r.to_dict() for r in rows]}


def upsert_alert_preference(
    ctx: PlatformContext,
    p: Principal,
    *,
    alert_type: str,
    enabled: bool = True,
    min_severity: str = "medium",
    recipients: list[str],
    dedup_window_minutes: int = 15,
) -> dict[str, Any]:
    authorize(p, "tenant.admin")
    if alert_type not in ALERT_TYPES:
        raise ValidationFailed(f"unsupported alert_type '{alert_type}'")
    if min_severity not in SEVERITY_RANK:
        raise ValidationFailed(f"unsupported min_severity '{min_severity}'")
    cleaned_recips = sorted({r.strip().lower() for r in recipients if r and "@" in r})
    now = _now()
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        pref = s.scalar(
            select(SecurityAlertPreference).where(SecurityAlertPreference.alert_type == alert_type)
        )
        if pref is None:
            pref = SecurityAlertPreference(
                tenant_id=p.tenant_id,
                alert_type=alert_type,
                enabled=enabled,
                min_severity=min_severity,
                recipients=cleaned_recips,
                dedup_window_minutes=max(1, min(dedup_window_minutes, 1440)),
            )
            s.add(pref)
        else:
            pref.enabled = enabled
            pref.min_severity = min_severity
            pref.recipients = cleaned_recips
            pref.dedup_window_minutes = max(1, min(dedup_window_minutes, 1440))
            pref.updated_at = now
        s.flush()
        return pref.to_dict()


def dispatch_alerts_for_event(s: Session, ctx: PlatformContext, event: SecurityEvent) -> int:
    alert_type = classify_alert_type(event)
    if alert_type is None:
        return 0
    pref = s.scalar(
        select(SecurityAlertPreference).where(
            SecurityAlertPreference.alert_type == alert_type,
            SecurityAlertPreference.enabled.is_(True),
        )
    )
    if pref is None or not pref.recipients:
        return 0
    if SEVERITY_RANK.get(event.severity, 0) < SEVERITY_RANK.get(pref.min_severity, 2):
        return 0

    now = _now()
    cutoff = now - timedelta(minutes=pref.dedup_window_minutes)
    subject, body = _render_branded_email(event, alert_type)
    dispatched = 0

    for recipient in pref.recipients:
        dedup_key = hashlib.sha256(
            f"{event.tenant_id}:{alert_type}:{event.action}:{recipient}".encode()
        ).hexdigest()
        recent = s.scalar(
            select(SecurityNotificationDelivery).where(
                SecurityNotificationDelivery.dedup_key == dedup_key,
                SecurityNotificationDelivery.created_at >= cutoff,
                SecurityNotificationDelivery.status.in_(("sent", "deduplicated")),
            )
        )
        if recent is not None:
            s.add(
                SecurityNotificationDelivery(
                    tenant_id=event.tenant_id,
                    event_id=event.id,
                    alert_type=alert_type,
                    recipient=recipient,
                    dedup_key=dedup_key,
                    status="deduplicated",
                    attempts=0,
                )
            )
            continue

        delivery = SecurityNotificationDelivery(
            tenant_id=event.tenant_id,
            event_id=event.id,
            alert_type=alert_type,
            recipient=recipient,
            dedup_key=dedup_key,
            status="pending",
            attempts=1,
        )
        s.add(delivery)
        try:
            ctx.mailer.send(Email(to=recipient, subject=subject, body=body))
            delivery.status = "sent"
            delivery.sent_at = now
            dispatched += 1
        except Exception as exc:  # noqa: BLE001
            log.warning("security_mail_alert_failed: %s", type(exc).__name__)
            delivery.status = "failed"
            delivery.last_error = f"{type(exc).__name__}: {str(exc)[:400]}"
            delivery.next_retry_at = now + timedelta(minutes=2)
    s.flush()
    return dispatched


def list_notification_deliveries(
    ctx: PlatformContext,
    p: Principal,
    *,
    limit: int = 50,
) -> dict[str, Any]:
    authorize(p, "audit.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        rows = s.scalars(
            select(SecurityNotificationDelivery)
            .order_by(SecurityNotificationDelivery.created_at.desc())
            .limit(min(limit, 200))
        ).all()
        return {"items": [r.to_dict() for r in rows]}


def retry_due_notifications_for_tenant(
    ctx: PlatformContext,
    tenant_id: uuid.UUID,
    *,
    actor_id: uuid.UUID | None = None,
    respect_schedule: bool = True,
) -> dict[str, int]:
    """Retry failed security alert deliveries for a tenant (used by worker & admin retry)."""
    now = _now()
    retried = 0
    succeeded = 0
    with tenant_session(tenant_id, ctx.engine, actor_id) as s:
        q = select(SecurityNotificationDelivery).where(
            SecurityNotificationDelivery.status == "failed",
            SecurityNotificationDelivery.attempts < 5,
        )
        if respect_schedule:
            q = q.where(
                (SecurityNotificationDelivery.next_retry_at.is_(None))
                | (SecurityNotificationDelivery.next_retry_at <= now)
            )
        failed = s.scalars(q).all()
        for d in failed:
            ev = s.get(SecurityEvent, d.event_id)
            if ev is None:
                continue
            retried += 1
            d.attempts += 1
            subject, body = _render_branded_email(ev, d.alert_type)
            try:
                ctx.mailer.send(Email(to=d.recipient, subject=subject, body=body))
                d.status = "sent"
                d.sent_at = now
                d.last_error = None
                d.next_retry_at = None
                succeeded += 1
            except Exception as exc:  # noqa: BLE001
                d.last_error = f"{type(exc).__name__}: {str(exc)[:400]}"
                d.next_retry_at = now + timedelta(minutes=2 * d.attempts)
        s.flush()
    return {"retried": retried, "succeeded": succeeded}


def retry_failed_notifications(ctx: PlatformContext, p: Principal) -> dict[str, Any]:
    authorize(p, "tenant.admin")
    return retry_due_notifications_for_tenant(
        ctx, p.tenant_id, actor_id=p.user_id, respect_schedule=False
    )


def delete_alert_preference(
    ctx: PlatformContext, p: Principal, pref_id: uuid.UUID
) -> dict[str, Any]:
    authorize(p, "tenant.admin")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        pref = s.get(SecurityAlertPreference, pref_id)
        if pref is None:
            raise NotFound("alert preference not found")
        s.delete(pref)
        s.flush()
        return {"deleted": True}
