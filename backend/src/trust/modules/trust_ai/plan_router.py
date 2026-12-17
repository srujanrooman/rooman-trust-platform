"""AI action plan HTTP API (/api/v1/ai/plans, /api/v1/ai/ledger, /api/v1/ai/tools)."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field

from trust.modules.trust_ai import plan_service
from trust.modules.trust_ai.tools import ToolRegistry
from trust.platform.authorization.policy import Principal
from trust.platform.identity.auth import get_ctx, require_permission

router = APIRouter(prefix="/api/v1/ai", tags=["trust_ai_plans"])
_EMPTY_REGISTRY = ToolRegistry()


def _registry(request: Request) -> ToolRegistry:
    reg = getattr(request.app.state, "ai_tool_registry", None)
    return reg if isinstance(reg, ToolRegistry) else _EMPTY_REGISTRY


class PlanStepIn(BaseModel):
    tool_key: str = Field(min_length=3, max_length=80)
    args: dict[str, Any] = Field(default_factory=dict)
    rationale: str = Field(min_length=1, max_length=1000)


class PlanCreateIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    goal: str = Field(min_length=1, max_length=4000)
    envelope: dict[str, Any]
    steps: list[PlanStepIn] = Field(min_length=1, max_length=plan_service.MAX_STEPS)
    agent_key: str | None = Field(default=None, max_length=80)
    source_job_id: uuid.UUID | None = None


class PlanDecisionIn(BaseModel):
    reason: str | None = Field(default=None, max_length=1000)


@router.get("/tools")
def list_tools(
    request: Request,
    p: Principal = Depends(require_permission("ai.plan.read")),
) -> dict[str, Any]:
    return {"items": _registry(request).describe()}


@router.get("/ledger")
def get_ledger(
    request: Request,
    p: Principal = Depends(require_permission("ai.plan.read")),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    return {"items": plan_service.list_ledger(get_ctx(request), p, limit=limit)}


@router.post("/plans", status_code=status.HTTP_201_CREATED)
def create_plan(
    body: PlanCreateIn,
    request: Request,
    p: Principal = Depends(require_permission("ai.plan.create")),
) -> dict[str, Any]:
    return plan_service.create_plan(
        get_ctx(request),
        p,
        _registry(request),
        title=body.title,
        goal=body.goal,
        envelope=body.envelope,
        steps=[s.model_dump() for s in body.steps],
        agent_key=body.agent_key,
        source_job_id=body.source_job_id,
    )


@router.get("/plans")
def list_plans(
    request: Request,
    p: Principal = Depends(require_permission("ai.plan.read")),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=100),
) -> dict[str, Any]:
    return {
        "items": plan_service.list_plans(get_ctx(request), p, status=status_filter, limit=limit)
    }


@router.get("/plans/{plan_id}")
def get_plan(
    plan_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(require_permission("ai.plan.read")),
) -> dict[str, Any]:
    return plan_service.get_plan(get_ctx(request), p, plan_id)


@router.post("/plans/{plan_id}/approve")
def approve_plan(
    plan_id: uuid.UUID,
    request: Request,
    body: PlanDecisionIn | None = None,
    p: Principal = Depends(require_permission("ai.plan.decide")),
) -> dict[str, Any]:
    return plan_service.approve_plan(
        get_ctx(request), p, plan_id, reason=body.reason if body else None
    )


@router.post("/plans/{plan_id}/reject")
def reject_plan(
    plan_id: uuid.UUID,
    body: PlanDecisionIn,
    request: Request,
    p: Principal = Depends(require_permission("ai.plan.decide")),
) -> dict[str, Any]:
    return plan_service.reject_plan(get_ctx(request), p, plan_id, reason=body.reason or "")


@router.post("/plans/{plan_id}/execute")
def execute_plan(
    plan_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(require_permission("ai.plan.decide")),
) -> dict[str, Any]:
    return plan_service.execute_plan(get_ctx(request), p, _registry(request), plan_id)


@router.post("/plans/{plan_id}/cancel")
def cancel_plan(
    plan_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(require_permission("ai.plan.create")),
) -> dict[str, Any]:
    return plan_service.cancel_plan(get_ctx(request), p, plan_id)
