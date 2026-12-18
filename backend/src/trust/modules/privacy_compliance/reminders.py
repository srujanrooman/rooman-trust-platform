"""Deadline reminders for privacy incidents and DSARs (issue 36).

A periodic sweep finds open items whose deadline is near or past and records one
``privacy.deadline.reminder`` outbox event per item and threshold. The event id is derived
from (entity, threshold), so a re-run of the sweep, a second worker or a retry can never
produce a second reminder. The notifications module turns the event into in-app notifications.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from trust.modules.privacy_compliance.depth_models import PrivacyIncident
from trust.modules.privacy_compliance.incidents import OPEN_CLOCK
from trust.modules.privacy_compliance.models import PrivacyRequest
from trust.platform.audit.service import record_tenant_event
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.outbox import OutboxEvent

# Deliberately not part of events.OUTBOX_PAYLOAD_SCHEMAS (the SDD-approved set of request/hold/
# retention events): this is an internal scheduling event. It carries references only (no
# titles, no subject data), so the payload stays PII-free.
PRIVACY_DEADLINE_REMINDER = "privacy.deadline.reminder"
DEFAULT_REMINDER_HOURS = (24, 4)
OPEN_DSAR_STATUSES = ("received", "identity_verified", "in_progress")
_NAMESPACE = uuid.UUID("5d0f4a1e-7a52-4c1b-9d0e-3c6f0b1f7a10")


def parse_reminder_hours(raw: str | None) -> tuple[int, ...]:
    """Parse '24,4' into (24, 4); junk and non-positive values are ignored."""
    if not raw:
        return DEFAULT_REMINDER_HOURS
    hours = sorted({int(x) for x in raw.split(",") if x.strip().isdigit() and int(x) > 0})
    return tuple(hours) or DEFAULT_REMINDER_HOURS


def threshold_for(remaining_hours: float, hours: tuple[int, ...]) -> str | None:
    """The most urgent threshold already crossed, or None when none has been.

    Only that one is returned, so a worker that was down for a while sends one catch-up
    reminder rather than a burst of stale ones.
    """
    if remaining_hours < 0:
        return "overdue"
    crossed = [h for h in hours if remaining_hours <= h]
    return f"t-{min(crossed)}h" if crossed else None


def reminder_event_id(entity_kind: str, entity_id: uuid.UUID, threshold: str) -> uuid.UUID:
    return uuid.uuid5(_NAMESPACE, f"{entity_kind}:{entity_id}:{threshold}")


def _emit(
    s: Any,
    *,
    tenant_id: uuid.UUID,
    entity_kind: str,
    entity_id: uuid.UUID,
    reference: str,
    threshold: str,
    deadline: datetime,
    owner_id: uuid.UUID | None,
    permission: str,
    action_url: str,
) -> bool:
    payload = {
        "entity_kind": entity_kind,  # 'incident' | 'dsar'
        "entity_id": str(entity_id),
        "reference": reference,
        "threshold": threshold,  # 't-<hours>h' or 'overdue'
        "deadline_at": deadline.isoformat(),
        "owner_id": str(owner_id) if owner_id else "",
        "notify_permission": permission,
        "action_url": action_url,
    }
    stmt = (
        pg_insert(OutboxEvent)
        .values(
            id=reminder_event_id(entity_kind, entity_id, threshold),
            tenant_id=tenant_id,
            type=PRIVACY_DEADLINE_REMINDER,
            schema_version=1,
            payload=payload,
            correlation_id=f"privacy-reminder-{entity_id}",
        )
        .on_conflict_do_nothing(index_elements=["id"])
        .returning(OutboxEvent.id)
    )
    if s.execute(stmt).scalar_one_or_none() is None:
        return False  # this threshold was already sent
    record_tenant_event(
        s,
        tenant_id=tenant_id,
        actor_id=None,
        actor_kind="system",
        action="privacy.deadline.reminder_raised",
        resource_kind="privacy_incident" if entity_kind == "incident" else "privacy_request",
        resource_id=entity_id,
        outcome="success",
        correlation_id=f"privacy-reminder-{entity_id}",
        metadata={"status": threshold},
    )
    return True


def run_deadline_reminder_sweep(
    ctx: PlatformContext,
    tenant_id: uuid.UUID,
    *,
    now: datetime | None = None,
    hours: tuple[int, ...] = DEFAULT_REMINDER_HOURS,
) -> int:
    """Raise due reminders for one tenant and deliver them. Returns how many were raised."""
    now = now or datetime.now(UTC)
    raised = 0
    with tenant_session(tenant_id, ctx.engine) as s:
        incidents = s.execute(
            select(PrivacyIncident)
            .where(PrivacyIncident.tenant_id == tenant_id, PrivacyIncident.status.in_(OPEN_CLOCK))
            .order_by(PrivacyIncident.notification_deadline, PrivacyIncident.id)
        ).scalars()
        for inc in incidents:
            remaining = (inc.notification_deadline - now).total_seconds() / 3600
            th = threshold_for(remaining, hours)
            if th is None:
                continue
            raised += _emit(
                s,
                tenant_id=tenant_id,
                entity_kind="incident",
                entity_id=inc.id,
                reference=f"{inc.severity} incident {str(inc.id)[:8]}",
                threshold=th,
                deadline=inc.notification_deadline,
                owner_id=inc.reported_by,
                permission="privacy.incident.manage",
                action_url="/compliance/incidents",
            )
        requests = s.execute(
            select(PrivacyRequest)
            .where(
                PrivacyRequest.tenant_id == tenant_id,
                PrivacyRequest.status.in_(OPEN_DSAR_STATUSES),
                PrivacyRequest.due_at.is_not(None),
            )
            .order_by(PrivacyRequest.due_at, PrivacyRequest.id)
        ).scalars()
        for req in requests:
            assert req.due_at is not None
            remaining = (req.due_at - now).total_seconds() / 3600
            th = threshold_for(remaining, hours)
            if th is None:
                continue
            raised += _emit(
                s,
                tenant_id=tenant_id,
                entity_kind="dsar",
                entity_id=req.id,
                reference=f"request {req.request_number}",
                threshold=th,
                deadline=req.due_at,
                owner_id=req.created_by,
                permission="privacy.request.manage",
                action_url=f"/compliance/requests/{req.id}",
            )
    if raised:
        ctx.dispatch_outbox(tenant_id)
    return raised
