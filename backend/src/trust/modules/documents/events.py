"""Event-driven invalidation subscriber for `trust.modules.documents`."""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from trust.modules.documents.service import invalidate_document_in_session
from trust.shared.outbox import EventEnvelope, EventSubscription

DOCUMENTS_CONSUMER = "documents.invalidation"
INVALIDATION_EVENT_TYPES = (
    "document.invalidated",
    "vendor.document.rejected",
    "form.attachment.quarantined",
    "form.attachment.rejected",
)


_ALLOWED_MODULES = frozenset({"vendors", "contracts", "forms"})


def handle_invalidation_event(session: Session, env: EventEnvelope) -> None:
    payload = env.payload
    raw_doc_id = (
        payload.get("source_document_id")
        or payload.get("document_id")
        or payload.get("attachment_id")
    )
    if not raw_doc_id:
        return
    try:
        doc_uuid = uuid.UUID(str(raw_doc_id))
    except ValueError:
        return
    source_module = str(
        payload.get("source_module")
        or (
            "vendors"
            if env.type.startswith("vendor.")
            else "forms"
            if env.type.startswith("form.")
            else ""
        )
    )
    if source_module not in _ALLOWED_MODULES:
        return
    invalidate_document_in_session(
        session,
        env.tenant_id,
        source_module,
        doc_uuid,
        reason=str(payload.get("reason") or env.type),
        correlation_id=env.correlation_id,
    )


def invalidation_subscription() -> EventSubscription:
    return EventSubscription(
        consumer=DOCUMENTS_CONSUMER,
        type_prefix="document.",
        handler=handle_invalidation_event,
    )
