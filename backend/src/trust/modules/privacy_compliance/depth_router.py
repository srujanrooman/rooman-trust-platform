"""Privacy incidents and DPIAs (/api/v1/privacy/incidents, /dpias)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from trust.modules.privacy_compliance import dpia, incidents
from trust.platform.authorization.policy import Principal
from trust.platform.identity.auth import get_ctx, get_principal

router = APIRouter(prefix="/api/v1/privacy", tags=["privacy_depth"])


class IncidentIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=8000)
    severity: str = Field(pattern="^(low|medium|high|critical)$")
    detected_at: datetime | None = None
    affected_subjects_estimate: int | None = Field(default=None, ge=0)
    data_categories: list[str] = Field(default_factory=list, max_length=30)
    processing_record_id: uuid.UUID | None = None
    window_hours: int = Field(default=incidents.DEFAULT_WINDOW_HOURS, ge=1, le=720)


class IncidentAssessIn(BaseModel):
    severity: str | None = Field(default=None, pattern="^(low|medium|high|critical)$")
    affected_subjects_estimate: int | None = Field(default=None, ge=0)
    data_categories: list[str] | None = Field(default=None, max_length=30)


class IncidentDecisionIn(BaseModel):
    notification_required: bool
    reason: str = Field(min_length=1, max_length=1000)


class IncidentNotifiedIn(BaseModel):
    notified_at: datetime
    reference: str = Field(min_length=1, max_length=300)


class DpiaCreateIn(BaseModel):
    processing_record_id: uuid.UUID
    title: str | None = Field(default=None, max_length=200)


class DpiaUpdateIn(BaseModel):
    risks: list[dict[str, Any]] | None = Field(default=None, max_length=dpia.MAX_RISKS)
    residual_risk: str | None = Field(default=None, pattern="^(low|medium|high)$")
    conclusion: str | None = Field(default=None, max_length=4000)


class DpiaDecisionIn(BaseModel):
    decision: str = Field(pattern="^(approved|rejected)$")
    reason: str | None = Field(default=None, max_length=1000)


# ---------------------------------------------------------------- incidents


@router.get("/incidents")
def list_incidents(
    request: Request,
    p: Principal = Depends(get_principal),
    status: str | None = Query(default=None, max_length=30),
) -> dict[str, Any]:
    return {"items": incidents.list_incidents(get_ctx(request), p, status=status)}


@router.post("/incidents", status_code=201)
def report_incident(
    body: IncidentIn, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return incidents.report_incident(get_ctx(request), p, **body.model_dump())


@router.get("/incidents/{incident_id}")
def get_incident(
    incident_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return incidents.get_incident(get_ctx(request), p, incident_id)


@router.post("/incidents/{incident_id}/assess")
def assess_incident(
    incident_id: uuid.UUID,
    body: IncidentAssessIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return incidents.assess_incident(get_ctx(request), p, incident_id, **body.model_dump())


@router.post("/incidents/{incident_id}/decide-notification")
def decide_notification(
    incident_id: uuid.UUID,
    body: IncidentDecisionIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return incidents.decide_notification(
        get_ctx(request),
        p,
        incident_id,
        notification_required=body.notification_required,
        reason=body.reason,
    )


@router.post("/incidents/{incident_id}/mark-notified")
def mark_notified(
    incident_id: uuid.UUID,
    body: IncidentNotifiedIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return incidents.mark_notified(
        get_ctx(request), p, incident_id, notified_at=body.notified_at, reference=body.reference
    )


@router.post("/incidents/{incident_id}/close")
def close_incident(
    incident_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return incidents.close_incident(get_ctx(request), p, incident_id)


# ---------------------------------------------------------------- DPIAs


@router.get("/dpias/screening")
def dpia_screening(request: Request, p: Principal = Depends(get_principal)) -> dict[str, Any]:
    return {"items": dpia.screening_report(get_ctx(request), p)}


@router.get("/dpias")
def list_dpias(
    request: Request,
    p: Principal = Depends(get_principal),
    status: str | None = Query(default=None, pattern="^(draft|submitted|approved|rejected)$"),
) -> dict[str, Any]:
    return {"items": dpia.list_dpias(get_ctx(request), p, status=status)}


@router.post("/dpias", status_code=201)
def create_dpia(
    body: DpiaCreateIn, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return dpia.create_dpia(
        get_ctx(request), p, processing_record_id=body.processing_record_id, title=body.title
    )


@router.get("/dpias/{dpia_id}")
def get_dpia(
    dpia_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return dpia.get_dpia(get_ctx(request), p, dpia_id)


@router.patch("/dpias/{dpia_id}")
def update_dpia(
    dpia_id: uuid.UUID,
    body: DpiaUpdateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return dpia.update_dpia(get_ctx(request), p, dpia_id, **body.model_dump())


@router.post("/dpias/{dpia_id}/submit")
def submit_dpia(
    dpia_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return dpia.submit_dpia(get_ctx(request), p, dpia_id)


@router.post("/dpias/{dpia_id}/decide")
def decide_dpia(
    dpia_id: uuid.UUID,
    body: DpiaDecisionIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return dpia.decide_dpia(
        get_ctx(request), p, dpia_id, decision=body.decision, reason=body.reason
    )
