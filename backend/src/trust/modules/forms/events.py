"""Step 16.9: Idempotent Forms domain event consumers (no direct cross-module imports)."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from trust.modules.forms.models import FormSubmission
from trust.platform.audit.service import record_tenant_event
from trust.shared.outbox import EventEnvelope, EventSubscription

FORMS_VENDOR_CONSUMER = "forms.vendor_observer"
FORMS_LIFECYCLE_CONSUMER = "forms.lifecycle"


def handle_vendor_event(session: Session, event: EventEnvelope) -> None:
    """Observe vendor onboarding status changes and record audit context for open submissions."""
    vendor_raw = event.payload.get("vendor_id")
    status_raw = event.payload.get("status")
    if not vendor_raw or not status_raw:
        return
    vendor_id = uuid.UUID(str(vendor_raw))
    status = str(status_raw)

    open_ids = [
        str(sid)
        for sid in session.execute(
            select(FormSubmission.id).where(
                FormSubmission.vendor_id == vendor_id,
                FormSubmission.status.in_(("draft", "returned_for_changes", "submitted")),
            )
        ).scalars()
    ]
    if open_ids:
        record_tenant_event(
            session,
            tenant_id=event.tenant_id,
            actor_id=None,
            actor_kind="system",
            action="form.vendor_status_observed",
            resource_kind="vendor",
            resource_id=vendor_id,
            outcome="success",
            correlation_id=event.correlation_id,
            metadata={"vendor_status": status, "open_submissions": open_ids[:20]},
        )


def handle_form_event(session: Session, event: EventEnvelope) -> None:
    """Process `form.*` outbox events idempotently (audit/notification hook)."""
    target_raw = (
        event.payload.get("submission_id") or event.payload.get("form_id") or str(event.event_id)
    )
    try:
        target_id: uuid.UUID | None = uuid.UUID(str(target_raw))
    except ValueError:
        target_id = None

    record_tenant_event(
        session,
        tenant_id=event.tenant_id,
        actor_id=None,
        actor_kind="system",
        action="form.event_processed",
        resource_kind="form_event",
        resource_id=target_id,
        outcome="success",
        correlation_id=event.correlation_id,
        metadata={"event_type": event.type, "event_id": str(event.event_id)},
    )


def vendor_subscription() -> EventSubscription:
    return EventSubscription(
        consumer=FORMS_VENDOR_CONSUMER,
        type_prefix="vendor.onboarding.",
        handler=handle_vendor_event,
    )


def lifecycle_subscription() -> EventSubscription:
    return EventSubscription(
        consumer=FORMS_LIFECYCLE_CONSUMER,
        type_prefix="form.",
        handler=handle_form_event,
    )
