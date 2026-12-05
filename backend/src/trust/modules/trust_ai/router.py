"""Trust AI HTTP API (/api/v1/ai/...)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Request, status
from pydantic import BaseModel, Field

from trust.modules.trust_ai.gateway import AIGateway
from trust.platform.authorization.policy import Principal
from trust.platform.identity.auth import get_ctx, require_permission
from trust.shared.errors import ValidationFailed

router = APIRouter(prefix="/api/v1/ai", tags=["trust_ai"])
_FALLBACK_GATEWAY = AIGateway()


def _gw(request: Request) -> AIGateway:
    gw = getattr(request.app.state, "ai_gateway", None)
    return gw if isinstance(gw, AIGateway) else _FALLBACK_GATEWAY


class AiJobCreateIn(BaseModel):
    task_key: str = Field(min_length=2, max_length=80)
    subject_module: str = Field(min_length=2, max_length=40)
    subject_id: uuid.UUID
    source_document_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)
    data_classification: str = Field(default="internal", max_length=20)


class AiResultReviewIn(BaseModel):
    decision: str = Field(pattern="^(accepted|edited|rejected)$")
    edited_output: dict[str, Any] | None = None
    reason: str | None = Field(default=None, max_length=1000)
    apply_to_record: bool = False
    finding_index: int | None = Field(default=None, ge=0)


@router.post("/jobs", status_code=status.HTTP_202_ACCEPTED)
def create_ai_job(
    body: AiJobCreateIn,
    request: Request,
    p: Principal = Depends(require_permission("ai.job.create")),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict[str, Any]:
    if not idempotency_key or not idempotency_key.strip():
        raise ValidationFailed("Idempotency-Key header is required")
    return _gw(request).submit_job(
        get_ctx(request),
        p,
        task_key=body.task_key,
        subject_module=body.subject_module,
        subject_id=body.subject_id,
        source_document_ids=body.source_document_ids,
        idempotency_key=idempotency_key.strip(),
        data_classification=body.data_classification,
    )


@router.get("/jobs")
def list_ai_jobs(
    request: Request,
    p: Principal = Depends(require_permission("ai.job.read")),
    status_filter: str | None = Query(default=None, alias="status"),
    task_key: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
) -> dict[str, Any]:
    return {
        "items": _gw(request).list_jobs(
            get_ctx(request), p, status=status_filter, task_key=task_key, limit=limit
        )
    }


@router.get("/jobs/{job_id}")
def get_ai_job(
    job_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(require_permission("ai.job.read")),
) -> dict[str, Any]:
    return _gw(request).get_job(get_ctx(request), p, job_id)


@router.post("/jobs/{job_id}/cancel")
def cancel_ai_job(
    job_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(require_permission("ai.job.create")),
) -> dict[str, Any]:
    return _gw(request).cancel_job(get_ctx(request), p, job_id)


@router.get("/usage")
def get_ai_usage(
    request: Request,
    p: Principal = Depends(require_permission("ai.job.read")),
) -> dict[str, Any]:
    return _gw(request).get_usage(get_ctx(request), p)


@router.get("/review-queue")
def get_ai_review_queue(
    request: Request,
    p: Principal = Depends(require_permission("ai.result.review")),
    subject_module: str | None = Query(default=None),
    task_key: str | None = Query(default=None),
    human_review_status: str | None = Query(default=None),
    apply_status: str | None = Query(default=None),
    subject_id: uuid.UUID | None = Query(default=None),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    return _gw(request).get_review_queue(
        get_ctx(request),
        p,
        subject_module=subject_module,
        task_key=task_key,
        human_review_status=human_review_status,
        apply_status=apply_status,
        subject_id=subject_id,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
    )


@router.get("/results/{result_id}")
def get_ai_result_detail(
    result_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(require_permission("ai.result.review")),
) -> dict[str, Any]:
    return _gw(request).get_result_detail(get_ctx(request), p, result_id)


@router.post("/results/{result_id}/review")
def review_ai_result(
    result_id: uuid.UUID,
    body: AiResultReviewIn,
    request: Request,
    p: Principal = Depends(require_permission("ai.result.review")),
) -> dict[str, Any]:
    return _gw(request).review_result(
        get_ctx(request),
        p,
        result_id,
        decision=body.decision,
        edited_output=body.edited_output,
        reason=body.reason,
        apply_to_record=body.apply_to_record,
        finding_index=body.finding_index,
    )
