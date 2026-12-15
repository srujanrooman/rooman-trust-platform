"""Notification Center HTTP API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from trust.modules.notifications import service
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.platform.identity.auth import get_principal

router = APIRouter(prefix="/api/v1/notifications", tags=["notifications"])


def _ctx(request: Request) -> PlatformContext:
    ctx: PlatformContext = request.app.state.ctx
    return ctx


class NotificationCreateIn(BaseModel):
    user_id: uuid.UUID
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=5000)
    kind: str = Field(default="info", pattern="^(info|warning|error|success|system)$")
    action_url: str | None = Field(default=None, max_length=512)
    action_label: str | None = Field(default=None, max_length=100)
    source_module: str | None = Field(default=None, max_length=40)
    expires_at: datetime | None = None


class NotificationUpdateIn(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    body: str | None = Field(default=None, min_length=1, max_length=5000)
    kind: str | None = Field(default=None, pattern="^(info|warning|error|success|system)$")
    action_url: str | None = Field(default=None, max_length=512)
    action_label: str | None = Field(default=None, max_length=100)
    expires_at: datetime | None = None


class NotificationOut(BaseModel):
    id: str
    tenant_id: str
    user_id: str
    title: str
    body: str
    kind: str
    status: str
    action_url: str | None
    action_label: str | None
    source_module: str | None
    source_event_id: str | None
    read_at: str | None
    read_by: str | None
    expires_at: str | None
    created_at: str
    updated_at: str
    is_read: bool


class PreferenceOut(BaseModel):
    id: str
    tenant_id: str
    user_id: str
    kind: str
    enabled: bool
    email_enabled: bool
    in_app_enabled: bool
    created_at: str
    updated_at: str


class PreferenceUpdateIn(BaseModel):
    enabled: bool | None = None
    email_enabled: bool | None = None
    in_app_enabled: bool | None = None


class DeliveryOut(BaseModel):
    id: str
    tenant_id: str
    notification_id: str
    channel: str
    status: str
    recipient: str | None
    attempts: int
    last_error: str | None
    next_retry_at: str | None
    sent_at: str | None
    created_at: str


@router.post("/", status_code=201)
def create_notification(
    body: NotificationCreateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> NotificationOut:
    result = service.create_notification(
        _ctx(request),
        p,
        user_id=body.user_id,
        title=body.title,
        body=body.body,
        kind=body.kind,
        action_url=body.action_url,
        action_label=body.action_label,
        source_module=body.source_module,
        expires_at=body.expires_at,
    )
    return NotificationOut(**result)


@router.get("/")
def list_notifications(
    request: Request,
    p: Principal = Depends(get_principal),
    status: str | None = Query(default=None, pattern="^(unread|read|archived)$"),
    kind: str | None = Query(default=None, pattern="^(info|warning|error|success|system)$"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    include_read: bool = Query(default=True),
) -> dict[str, Any]:
    result = service.list_notifications(
        _ctx(request),
        p,
        status=status,
        kind=kind,
        limit=limit,
        offset=offset,
        include_read=include_read,
    )
    return {
        "items": [NotificationOut(**i) for i in result["items"]],
        "limit": result["limit"],
        "offset": result["offset"],
    }


@router.get("/unread-count")
def get_unread_count(
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.get_unread_count(_ctx(request), p)


@router.get("/preferences")
def list_preferences(
    request: Request,
    p: Principal = Depends(get_principal),
) -> list[PreferenceOut]:
    items = service.list_preferences(_ctx(request), p)
    return [PreferenceOut(**i) for i in items]


@router.get("/deliveries")
def list_deliveries(
    request: Request,
    p: Principal = Depends(get_principal),
    notification_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    result = service.list_deliveries(
        _ctx(request),
        p,
        notification_id=notification_id,
        limit=limit,
    )
    return {"items": [DeliveryOut(**i) for i in result["items"]]}


@router.get("/{notification_id}")
def get_notification(
    notification_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> NotificationOut:
    result = service.get_notification(_ctx(request), p, notification_id)
    return NotificationOut(**result)


@router.patch("/{notification_id}/read")
def mark_read(
    notification_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> NotificationOut:
    result = service.mark_read(_ctx(request), p, notification_id)
    return NotificationOut(**result)


@router.post("/read-all")
def mark_all_read(
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.mark_all_read(_ctx(request), p)


@router.delete("/{notification_id}")
def delete_notification(
    notification_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.delete_notification(_ctx(request), p, notification_id)


@router.patch("/preferences/{kind}")
def upsert_preference(
    kind: str,
    body: PreferenceUpdateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> PreferenceOut:
    result = service.upsert_preference(
        _ctx(request),
        p,
        kind=kind,
        enabled=body.enabled,
        email_enabled=body.email_enabled,
        in_app_enabled=body.in_app_enabled,
    )
    return PreferenceOut(**result)


@router.delete("/preferences/{kind}")
def delete_preference(
    kind: str,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.delete_preference(_ctx(request), p, kind)
