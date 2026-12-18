"""Turns `privacy.deadline.reminder` outbox events into in-app notifications (issue 36)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from trust.modules.notifications.models import Notification
from trust.platform.authorization.models import MembershipRole, RolePermission
from trust.platform.tenancy.models import Membership
from trust.shared.outbox import EventEnvelope, EventSubscription

PRIVACY_REMINDER_CONSUMER = "notifications.privacy_deadline"
_NS = uuid.UUID("0b7c9d52-3f56-4a52-8f0e-6e1d5a9b2c44")


def _recipients(s: Session, event: EventEnvelope) -> list[uuid.UUID]:
    """The item's owner plus every active member holding the named permission.

    Everything is read under the event's tenant context, so recipients can only ever be
    members of that tenant.
    """
    permission = str(event.payload.get("notify_permission") or "")
    holders: set[uuid.UUID] = set()
    if permission:
        holders.update(
            s.execute(
                select(Membership.user_id)
                .join(MembershipRole, MembershipRole.membership_id == Membership.id)
                .join(RolePermission, RolePermission.role_id == MembershipRole.role_id)
                .where(
                    Membership.tenant_id == event.tenant_id,
                    Membership.status == "active",
                    RolePermission.permission_key == permission,
                )
            ).scalars()
        )
    owner = str(event.payload.get("owner_id") or "")
    if owner:
        owner_id = uuid.UUID(owner)
        active_owner = s.execute(
            select(Membership.user_id).where(
                Membership.tenant_id == event.tenant_id,
                Membership.user_id == owner_id,
                Membership.status == "active",
            )
        ).scalar_one_or_none()
        if active_owner is not None:
            holders.add(active_owner)
    return sorted(holders)


def _text(payload: dict[str, Any]) -> tuple[str, str, str]:
    threshold = str(payload.get("threshold", ""))
    ref = str(payload.get("reference", "item"))
    deadline = str(payload.get("deadline_at", ""))
    try:
        when = datetime.fromisoformat(deadline).strftime("%Y-%m-%d %H:%M UTC")
    except ValueError:
        when = deadline
    kind = (
        "notification deadline" if payload.get("entity_kind") == "incident" else "response due date"
    )
    if threshold == "overdue":
        return ("error", f"Overdue: {ref}", f"The {kind} for {ref} passed at {when}.")
    hours = threshold.removeprefix("t-").removesuffix("h")
    return (
        "warning",
        f"Due soon: {ref}",
        f"The {kind} for {ref} is within {hours} hours ({when}).",
    )


def handle_privacy_deadline(session: Session, event: EventEnvelope) -> None:
    kind, title, body = _text(event.payload)
    for user_id in _recipients(session, event):
        # No ON CONFLICT: that needs SELECT visibility, which the per-user notification policy
        # denies here. Exactly-once comes from inbox_processed (same transaction) plus a
        # primary key derived from (event, user).
        session.execute(
            insert(Notification).values(
                id=uuid.uuid5(_NS, f"{event.event_id}:{user_id}"),
                tenant_id=event.tenant_id,
                user_id=user_id,
                title=title[:200],
                body=body,
                kind=kind,
                status="unread",
                action_url=str(event.payload.get("action_url") or "") or None,
                action_label="Open",
                source_module="privacy_compliance",
                source_event_id=event.event_id,
            )
        )


def privacy_deadline_subscription() -> EventSubscription:
    return EventSubscription(
        consumer=PRIVACY_REMINDER_CONSUMER,
        type_prefix="privacy.deadline.",
        handler=handle_privacy_deadline,
    )
