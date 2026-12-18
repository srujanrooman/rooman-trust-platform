"""Standalone Calendar HTTP API (B-08)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from trust.modules.calendar import service
from trust.platform.authorization.policy import Principal
from trust.platform.identity.auth import get_ctx, get_principal

router = APIRouter(prefix="/api/v1/calendar", tags=["calendar"])


class EventCreateIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    event_type: str = Field(default="reminder")
    start_at: datetime
    end_at: datetime | None = None
    all_day: bool = False
    recurrence_rule: str = Field(default="none")
    reminder_minutes_before: int | None = Field(default=None, ge=0, le=43200)
    source_module: str | None = Field(default=None, max_length=50)
    source_id: str | None = Field(default=None, max_length=100)


class EventUpdateIn(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    status: str | None = None
    start_at: datetime | None = None
    end_at: datetime | None = None


@router.post("/events", status_code=201)
def create_event(
    body: EventCreateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.create_event(
        get_ctx(request),
        p,
        title=body.title,
        start_at=body.start_at,
        end_at=body.end_at,
        description=body.description,
        event_type=body.event_type,
        all_day=body.all_day,
        recurrence_rule=body.recurrence_rule,
        reminder_minutes_before=body.reminder_minutes_before,
        source_module=body.source_module,
        source_id=body.source_id,
    )


@router.get("/events")
def list_events(
    request: Request,
    event_type: str | None = Query(default=None),
    status: str | None = Query(default=None),
    source_module: str | None = Query(default=None),
    start_from: datetime | None = Query(default=None),
    start_to: datetime | None = Query(default=None),
    limit: int = Query(default=service.DEFAULT_PAGE_SIZE, ge=1, le=service.MAX_PAGE_SIZE),
    offset: int = Query(default=0, ge=0),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.list_events(
        get_ctx(request),
        p,
        event_type=event_type,
        status=status,
        source_module=source_module,
        start_from=start_from,
        start_to=start_to,
        limit=limit,
        offset=offset,
    )


@router.get("/events/{event_id}")
def get_event(
    event_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.get_event(get_ctx(request), p, event_id)


@router.patch("/events/{event_id}")
def update_event(
    event_id: uuid.UUID,
    body: EventUpdateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.update_event(
        get_ctx(request),
        p,
        event_id,
        title=body.title,
        description=body.description,
        status=body.status,
        start_at=body.start_at,
        end_at=body.end_at,
    )


@router.delete("/events/{event_id}")
def delete_event(
    event_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.delete_event(get_ctx(request), p, event_id)
