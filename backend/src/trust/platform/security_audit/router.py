from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, Field

from trust.platform.authorization.policy import Principal
from trust.platform.identity.auth import get_ctx, get_principal
from trust.platform.security_audit import alerts, exports, service, siem

router = APIRouter(prefix="/api/v1/security-audit", tags=["security-audit"])

MIME_BY_FMT = {
    "csv": "text/csv; charset=utf-8",
    "pdf": "application/pdf",
    "json": "application/json",
    "cef": "text/plain; charset=utf-8",
}


class ExportCreateIn(BaseModel):
    format: str = "csv"
    category: str | None = None
    severity: str | None = None
    outcome: str | None = None
    date_from: datetime | None = None
    date_to: datetime | None = None
    schedule_cron: str | None = None


class AlertPrefUpsertIn(BaseModel):
    alert_type: str = Field(min_length=2, max_length=80)
    enabled: bool = True
    min_severity: str = "medium"
    recipients: list[str] = Field(default_factory=list)
    dedup_window_minutes: int = Field(default=15, ge=1, le=1440)


class SiemSubCreateIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    url: str = Field(min_length=8, max_length=512)
    format: str = "json"
    event_categories: list[str] = Field(default_factory=list)
    min_severity: str = "info"
    retention_days: int = Field(default=90, ge=7, le=3650)


@router.get("/dashboard")
def get_dashboard(request: Request, p: Principal = Depends(get_principal)) -> dict[str, Any]:
    return service.get_security_dashboard(get_ctx(request), p)


@router.get("/events")
def list_events(
    request: Request,
    user_id: uuid.UUID | None = Query(default=None),
    category: str | None = Query(default=None),
    action: str | None = Query(default=None),
    resource_kind: str | None = Query(default=None),
    outcome: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.list_security_events(
        get_ctx(request),
        p,
        user_id=user_id,
        category=category,
        action=action,
        resource_kind=resource_kind,
        outcome=outcome,
        severity=severity,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
    )


@router.get("/events/verify-chain")
def verify_chain(request: Request, p: Principal = Depends(get_principal)) -> dict[str, Any]:
    return service.verify_security_event_chain(get_ctx(request), p)


@router.post("/exports", status_code=status.HTTP_201_CREATED)
def create_export(
    request: Request,
    body: ExportCreateIn,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return exports.create_audit_export(
        get_ctx(request),
        p,
        format=body.format,
        category=body.category,
        severity=body.severity,
        outcome=body.outcome,
        date_from=body.date_from,
        date_to=body.date_to,
        schedule_cron=body.schedule_cron,
    )


@router.get("/exports")
def list_exports(request: Request, p: Principal = Depends(get_principal)) -> dict[str, Any]:
    return exports.list_audit_exports(get_ctx(request), p)


@router.post("/exports/run-scheduled")
def run_scheduled_exports_ep(
    request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return exports.run_scheduled_exports(get_ctx(request), p)


@router.get("/exports/{export_id}/download")
def download_export(
    request: Request,
    export_id: uuid.UUID,
    p: Principal = Depends(get_principal),
) -> Response:
    fmt, data = exports.download_audit_export(get_ctx(request), p, export_id)
    return Response(
        content=data,
        media_type=MIME_BY_FMT.get(fmt, "application/octet-stream"),
        headers={"Content-Disposition": f'attachment; filename="audit-report-{export_id}.{fmt}"'},
    )


@router.get("/alerts/preferences")
def list_alert_prefs(request: Request, p: Principal = Depends(get_principal)) -> dict[str, Any]:
    return alerts.list_alert_preferences(get_ctx(request), p)


@router.put("/alerts/preferences")
def upsert_alert_pref(
    request: Request,
    body: AlertPrefUpsertIn,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return alerts.upsert_alert_preference(
        get_ctx(request),
        p,
        alert_type=body.alert_type,
        enabled=body.enabled,
        min_severity=body.min_severity,
        recipients=body.recipients,
        dedup_window_minutes=body.dedup_window_minutes,
    )


@router.get("/alerts/deliveries")
def list_alert_deliveries(
    request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return alerts.list_notification_deliveries(get_ctx(request), p)


@router.post("/alerts/deliveries/retry")
def retry_alert_deliveries(
    request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return alerts.retry_failed_notifications(get_ctx(request), p)


@router.post("/siem/subscriptions", status_code=status.HTTP_201_CREATED)
def create_siem_sub(
    request: Request,
    body: SiemSubCreateIn,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return siem.create_siem_subscription(
        get_ctx(request),
        p,
        name=body.name,
        url=body.url,
        format=body.format,
        event_categories=body.event_categories,
        min_severity=body.min_severity,
        retention_days=body.retention_days,
    )


@router.get("/siem/subscriptions")
def list_siem_subs(request: Request, p: Principal = Depends(get_principal)) -> dict[str, Any]:
    return siem.list_siem_subscriptions(get_ctx(request), p)


@router.delete("/siem/subscriptions/{sub_id}")
def delete_siem_sub(
    request: Request, sub_id: uuid.UUID, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return siem.delete_siem_subscription(get_ctx(request), p, sub_id)


@router.get("/siem/deliveries")
def list_siem_deliveries(
    request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return siem.list_siem_deliveries(get_ctx(request), p)


@router.post("/siem/deliveries/retry")
def retry_siem_deliveries(
    request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return siem.retry_siem_deliveries(get_ctx(request), p)
