"""Standalone cross-module Calendar service (B-08)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select

from trust.modules.calendar.models import CalendarEvent
from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import NotFound, ValidationFailed

VALID_EVENT_TYPES = frozenset({"meeting", "deadline", "reminder", "renewal", "task"})
VALID_RECURRENCE = frozenset({"none", "daily", "weekly", "monthly"})
VALID_STATUSES = frozenset({"scheduled", "completed", "cancelled"})


def _view(e: CalendarEvent) -> dict[str, Any]:
    return {
        "id": str(e.id),
        "tenant_id": str(e.tenant_id),
        "owner_id": str(e.owner_id),
        "title": e.title,
        "description": e.description,
        "event_type": e.event_type,
        "start_at": e.start_at.isoformat(),
        "end_at": e.end_at.isoformat() if e.end_at else None,
        "all_day": e.all_day,
        "recurrence_rule": e.recurrence_rule,
        "reminder_minutes_before": e.reminder_minutes_before,
        "source_module": e.source_module,
        "source_id": e.source_id,
        "status": e.status,
        "created_at": e.created_at.isoformat() if e.created_at else None,
        "updated_at": e.updated_at.isoformat() if e.updated_at else None,
    }


def create_event(
    ctx: PlatformContext,
    p: Principal,
    *,
    title: str,
    start_at: datetime,
    end_at: datetime | None = None,
    description: str | None = None,
    event_type: str = "reminder",
    all_day: bool = False,
    recurrence_rule: str = "none",
    reminder_minutes_before: int | None = None,
    source_module: str | None = None,
    source_id: str | None = None,
) -> dict[str, Any]:
    authorize(p, "contract.read")
    clean_title = title.strip()
    if not clean_title:
        raise ValidationFailed("title is required")
    if event_type not in VALID_EVENT_TYPES:
        raise ValidationFailed("invalid event_type")
    if recurrence_rule not in VALID_RECURRENCE:
        raise ValidationFailed("invalid recurrence_rule")
    if end_at is not None and end_at < start_at:
        raise ValidationFailed("end_at must be after start_at")

    now = datetime.now(UTC)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        ev = CalendarEvent(
            id=uuid.uuid4(),
            tenant_id=p.tenant_id,
            owner_id=p.user_id,
            title=clean_title,
            description=description.strip() if description else None,
            event_type=event_type,
            start_at=start_at,
            end_at=end_at,
            all_day=all_day,
            recurrence_rule=recurrence_rule,
            reminder_minutes_before=reminder_minutes_before,
            source_module=source_module or "manual",
            source_id=source_id,
            status="scheduled",
            created_at=now,
            updated_at=now,
        )
        s.add(ev)
        s.flush()
        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            action="calendar.event.created",
            resource_kind="calendar_event",
            resource_id=ev.id,
            outcome="success",
            correlation_id=p.correlation_id,
            metadata={"event_type": event_type},
        )
        return _view(ev)


DEFAULT_PAGE_SIZE = 100
MAX_PAGE_SIZE = 500


def list_events(
    ctx: PlatformContext,
    p: Principal,
    *,
    event_type: str | None = None,
    status: str | None = None,
    source_module: str | None = None,
    start_from: datetime | None = None,
    start_to: datetime | None = None,
    limit: int = DEFAULT_PAGE_SIZE,
    offset: int = 0,
) -> dict[str, Any]:
    """One page of events, earliest start first: ``{items, total, limit, offset}``.

    ``limit`` is clamped to 1..MAX_PAGE_SIZE and ``offset`` to >= 0. ``id`` is the final
    tie-breaker so events sharing a start time never repeat or skip across pages.
    """
    authorize(p, "contract.read")
    limit = max(1, min(limit, MAX_PAGE_SIZE))
    offset = max(0, offset)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        stmt = select(CalendarEvent).where(CalendarEvent.tenant_id == p.tenant_id)
        if event_type:
            stmt = stmt.where(CalendarEvent.event_type == event_type)
        if status:
            stmt = stmt.where(CalendarEvent.status == status)
        if source_module:
            stmt = stmt.where(CalendarEvent.source_module == source_module)
        if start_from:
            stmt = stmt.where(CalendarEvent.start_at >= start_from)
        if start_to:
            stmt = stmt.where(CalendarEvent.start_at <= start_to)
        total = s.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        page = stmt.order_by(CalendarEvent.start_at.asc(), CalendarEvent.id.asc())
        rows = list(s.execute(page.limit(limit).offset(offset)).scalars())
        return {
            "items": [_view(e) for e in rows],
            "total": int(total),
            "limit": limit,
            "offset": offset,
        }


def get_event(ctx: PlatformContext, p: Principal, event_id: uuid.UUID) -> dict[str, Any]:
    authorize(p, "contract.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        ev = s.execute(
            select(CalendarEvent).where(
                CalendarEvent.id == event_id, CalendarEvent.tenant_id == p.tenant_id
            )
        ).scalar_one_or_none()
        if ev is None:
            raise NotFound("calendar event not found")
        return _view(ev)


def update_event(
    ctx: PlatformContext,
    p: Principal,
    event_id: uuid.UUID,
    *,
    title: str | None = None,
    description: str | None = None,
    status: str | None = None,
    start_at: datetime | None = None,
    end_at: datetime | None = None,
) -> dict[str, Any]:
    authorize(p, "contract.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        ev = s.execute(
            select(CalendarEvent).where(
                CalendarEvent.id == event_id, CalendarEvent.tenant_id == p.tenant_id
            )
        ).scalar_one_or_none()
        if ev is None:
            raise NotFound("calendar event not found")
        if title is not None:
            clean = title.strip()
            if not clean:
                raise ValidationFailed("title cannot be empty")
            ev.title = clean
        if description is not None:
            ev.description = description.strip() or None
        if status is not None:
            if status not in VALID_STATUSES:
                raise ValidationFailed("invalid status")
            ev.status = status
        if start_at is not None:
            ev.start_at = start_at
        if end_at is not None:
            ev.end_at = end_at
        if ev.end_at is not None and ev.end_at < ev.start_at:
            raise ValidationFailed("end_at must be after start_at")
        ev.updated_at = datetime.now(UTC)
        s.flush()
        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            action="calendar.event.updated",
            resource_kind="calendar_event",
            resource_id=ev.id,
            outcome="success",
            correlation_id=p.correlation_id,
        )
        return _view(ev)


def delete_event(ctx: PlatformContext, p: Principal, event_id: uuid.UUID) -> dict[str, Any]:
    authorize(p, "contract.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        ev = s.execute(
            select(CalendarEvent).where(
                CalendarEvent.id == event_id, CalendarEvent.tenant_id == p.tenant_id
            )
        ).scalar_one_or_none()
        if ev is None:
            raise NotFound("calendar event not found")
        s.delete(ev)
        s.flush()
        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            action="calendar.event.deleted",
            resource_kind="calendar_event",
            resource_id=event_id,
            outcome="success",
            correlation_id=p.correlation_id,
        )
        return {"deleted": True, "id": str(event_id)}
