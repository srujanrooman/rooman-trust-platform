"""UEBA (User and Entity Behavior Analytics) HTTP API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.platform.identity.auth import get_principal
from trust.platform.security_audit import ueba_service as ue_service
from trust.platform.security_audit.ueba_models import UebaAnomaly

router = APIRouter(prefix="/api/v1/ueba", tags=["ueba"])


def _ctx(request: Request) -> PlatformContext:
        return request.app.state.ctx


# --- Schemas ---


class BaselineComputeIn(BaseModel):
    lookback_days: int = Field(default=30, ge=1, le=365)


class BaselineOut(BaseModel):
    tenant_id: str
    baselines_computed: int
    lookback_days: int
    baselines: list[dict[str, Any]]


class AnomalyDetectionIn(BaseModel):
    lookback_days: int = Field(default=7, ge=1, le=365)
    z_score_threshold: float = Field(default=3.0, ge=0.1, le=10.0)


class AnomalyOut(BaseModel):
    id: str
    tenant_id: str
    user_id: str
    anomaly_type: str
    severity: str
    score: float
    confidence: float
    description: str | None
    evidence: dict[str, Any]
    detected_at: str
    resolved_at: str | None
    resolved_by: str | None
    resolution_note: str | None
    created_at: str


class AnomalyListOut(BaseModel):
    items: list[AnomalyOut]
    limit: int
    offset: int


class UebaSummaryOut(BaseModel):
    tenant_id: str
    total_baselines: int
    total_anomalies: int
    unresolved_anomalies: int
    critical_anomalies: int
    high_anomalies: int


# --- Routes ---


@router.post("/baseline/compute", status_code=201)
def compute_baseline(
    body: BaselineComputeIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> BaselineOut:
    """Compute baseline behavior models for all users in the tenant.
    Requires tenant.admin."""
    result = ue_service.compute_baselines(
        _ctx(request),
        p,
        lookback_days=body.lookback_days,
    )
    return BaselineOut(**result)


@router.post("/detect", status_code=201)
def detect_anomalies(
    body: AnomalyDetectionIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> AnomalyListOut:
    """Detect anomalies by comparing recent behavior to baselines.
    Requires tenant.admin."""
    result = ue_service.detect_anomalies(
        _ctx(request),
        p,
        lookback_days=body.lookback_days,
        z_score_threshold=body.z_score_threshold,
    )
    items = [
        UebaAnomaly(
            id=uuid.UUID(a["id"]),
            tenant_id=uuid.UUID(a["tenant_id"]),
            user_id=uuid.UUID(a["user_id"]),
            anomaly_type=a["anomaly_type"],
            severity=a["severity"],
            score=a["score"],
            confidence=a["confidence"],
            description=a.get("description"),
            evidence_json=a.get("evidence", {}),
            detected_at=datetime.fromisoformat(a["detected_at"]),
            resolved_at=(
                datetime.fromisoformat(a["resolved_at"])
                if a.get("resolved_at")
                else None
            ),
            resolved_by=(
                uuid.UUID(a["resolved_by"]) if a.get("resolved_by") else None
            ),
            resolution_note=a.get("resolution_note"),
            created_at=datetime.fromisoformat(a["created_at"]),
        )
        for a in result["items"]
    ]
    return AnomalyListOut(
        items=items,
        limit=len(items),
        offset=0,
    )


@router.get("/anomalies")
def list_anomalies(
    request: Request,
    p: Principal = Depends(get_principal),
    user_id: uuid.UUID | None = Query(default=None),
    anomaly_type: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> AnomalyListOut:
    """List anomaly detections. Requires tenant.admin."""
    result = ue_service.list_anomalies(
        _ctx(request),
        p,
        user_id=user_id,
        anomaly_type=anomaly_type,
        severity=severity,
        limit=limit,
        offset=offset,
    )
    items = [
        UebaAnomaly(
            id=uuid.UUID(a["id"]),
            tenant_id=uuid.UUID(a["tenant_id"]),
            user_id=uuid.UUID(a["user_id"]),
            anomaly_type=a["anomaly_type"],
            severity=a["severity"],
            score=a["score"],
            confidence=a["confidence"],
            description=a.get("description"),
            evidence_json=a.get("evidence", {}),
            detected_at=datetime.fromisoformat(a["detected_at"]),
            resolved_at=(
                datetime.fromisoformat(a["resolved_at"])
                if a.get("resolved_at")
                else None
            ),
            resolved_by=(
                uuid.UUID(a["resolved_by"]) if a.get("resolved_by") else None
            ),
            resolution_note=a.get("resolution_note"),
            created_at=datetime.fromisoformat(a["created_at"]),
        )
        for a in result["items"]
    ]
    return AnomalyListOut(
        items=items,
        limit=result["limit"],
        offset=result["offset"],
    )


@router.get("/anomalies/{anomaly_id}")
def get_anomaly(
    anomaly_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> AnomalyOut:
    """Get a single anomaly. Requires tenant.admin."""
    result = ue_service.get_anomaly(_ctx(request), p, str(anomaly_id))
    return AnomalyOut(**result)


@router.post("/anomalies/{anomaly_id}/resolve")
def resolve_anomaly(
    anomaly_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
    resolution_note: str | None = Query(default=None),
) -> AnomalyOut:
    """Mark an anomaly as resolved. Requires tenant.admin."""
    result = ue_service.resolve_anomaly(
        _ctx(request),
        p,
        str(anomaly_id),
        resolution_note=resolution_note,
    )
    return AnomalyOut(**result)


@router.get("/summary")
def get_ueba_summary(
    request: Request,
    p: Principal = Depends(get_principal),
) -> UebaSummaryOut:
    """Get UEBA summary statistics. Requires tenant.admin."""
    result = ue_service.get_ueba_summary(_ctx(request), p)
    return UebaSummaryOut(**result)
