"""Compliance report HTTP API."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from trust.modules.privacy_compliance.compliance_reports import (
    generate_report,
    get_report_frameworks,
    list_reports,
)
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.platform.identity.auth import get_principal

router = APIRouter(prefix="/api/v1/privacy/compliance-reports", tags=["compliance-reports"])


def _ctx(request: Request) -> PlatformContext:
        return request.app.state.ctx


class ReportCreateIn(BaseModel):
    framework: str = Field(default="soc2", pattern="^(soc2|iso27001)$")
    framework_version: str = Field(default="2024")
    report_format: str = Field(default="json", pattern="^(json|pdf)$")
    date_from: datetime | None = None
    date_to: datetime | None = None
    filters: dict[str, Any] = Field(default_factory=dict)


class ReportOut(BaseModel):
    id: str
    tenant_id: str
    framework: str
    framework_version: str
    report_format: str
    status: str
    filters_json: dict[str, Any]
    date_from: str | None
    date_to: str | None
    row_count: int
    content_type: str
    generated_by: str
    generated_at: str
    download_expires_at: str | None
    created_at: str
    content: dict[str, Any] | None = None


@router.post("/", status_code=201)
def create_compliance_report(
    body: ReportCreateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> ReportOut:
    result = generate_report(
        _ctx(request),
        p,
        framework=body.framework,
        framework_version=body.framework_version,
        report_format=body.report_format,
        date_from=body.date_from,
        date_to=body.date_to,
        filters=body.filters,
    )
    return ReportOut(**result)


@router.get("/")
def list_compliance_reports(
    request: Request,
    p: Principal = Depends(get_principal),
    framework: str | None = Query(default=None, pattern="^(soc2|iso27001)$"),
    status: str | None = Query(default=None, pattern="^(generating|completed|failed)$"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    result = list_reports(
        _ctx(request), p, framework=framework, status=status, limit=limit, offset=offset
    )
    return result


@router.get("/frameworks")
def get_frameworks() -> dict[str, Any]:
    return get_report_frameworks()


@router.get("/{report_id}")
def get_compliance_report(
    report_id: str,
    request: Request,
    p: Principal = Depends(get_principal),
) -> ReportOut:
    # In-memory generation: reports are not persisted yet, so return not found
    # for direct lookups until DB persistence is added
    from trust.shared.errors import NotFound

    raise NotFound("compliance report not found")
