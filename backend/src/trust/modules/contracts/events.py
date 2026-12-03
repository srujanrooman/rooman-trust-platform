"""Idempotent consumer for vendor onboarding lifecycle events (`vendor.onboarding.*`)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from trust.modules.contracts.models import Contract, VendorEligibilityCache
from trust.platform.audit.service import record_tenant_event
from trust.shared.outbox import EventEnvelope, EventSubscription

CONSUMER_NAME = "contracts.vendor_eligibility"


def _vendor_flag_for(status: str) -> str:
    if status == "active":
        return "active"
    if status == "suspended":
        return "suspended"
    return "inactive"


def handle_vendor_event(session: Session, event: EventEnvelope) -> None:
    """Update the contracts vendor-eligibility cache and flag open contracts on vendor changes."""
    vendor_raw = event.payload.get("vendor_id")
    status_raw = event.payload.get("status")
    if not vendor_raw or not status_raw:
        return
    vendor_id = uuid.UUID(str(vendor_raw))
    status = str(status_raw)
    now = datetime.now(UTC)

    stmt = (
        pg_insert(VendorEligibilityCache)
        .values(
            tenant_id=event.tenant_id,
            vendor_id=vendor_id,
            vendor_status=status,
            last_event_id=event.event_id,
            updated_at=now,
        )
        .on_conflict_do_update(
            constraint="uq_vendor_eligibility_tenant_vendor",
            set_={
                "vendor_status": status,
                "last_event_id": event.event_id,
                "updated_at": now,
            },
        )
    )
    session.execute(stmt)

    flag = _vendor_flag_for(status)
    contracts = (
        session.execute(
            select(Contract).where(
                Contract.vendor_id == vendor_id,
                Contract.status != "archived",
            )
        )
        .scalars()
        .all()
    )
    updated_ids: list[str] = []
    for c in contracts:
        if c.vendor_status_flag != flag:
            c.vendor_status_flag = flag
            c.updated_at = now
            updated_ids.append(str(c.id))
    if updated_ids:
        record_tenant_event(
            session,
            tenant_id=event.tenant_id,
            actor_id=None,
            actor_kind="system",
            action="contract.vendor_eligibility_updated",
            resource_kind="vendor",
            resource_id=vendor_id,
            outcome="success",
            correlation_id=event.correlation_id,
            metadata={"vendor_status": status, "flag": flag, "contracts": updated_ids[:20]},
        )


def subscription() -> EventSubscription:
    return EventSubscription(
        consumer=CONSUMER_NAME,
        type_prefix="vendor.onboarding.",
        handler=handle_vendor_event,
    )
