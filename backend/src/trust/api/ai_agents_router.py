"""HTTP entry points for AI agents (/api/v1/ai/agents/...)."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from trust.api.ai_agents import (
    propose_dpia_drafts,
    propose_dsar_search_plan,
    propose_vendor_onboarding,
)
from trust.modules.trust_ai.tools import ToolRegistry
from trust.platform.authorization.policy import Principal
from trust.platform.identity.auth import get_ctx, require_permission

router = APIRouter(prefix="/api/v1/ai/agents", tags=["trust_ai_agents"])


class VendorOnboardingIn(BaseModel):
    vendor_id: uuid.UUID


@router.post("/vendor-onboarding/propose")
def propose_onboarding_plan(
    body: VendorOnboardingIn,
    request: Request,
    p: Principal = Depends(require_permission("ai.plan.create")),
) -> dict[str, Any]:
    registry = request.app.state.ai_tool_registry
    assert isinstance(registry, ToolRegistry)
    return propose_vendor_onboarding(get_ctx(request), p, registry, body.vendor_id)


class DsarSearchIn(BaseModel):
    request_id: uuid.UUID


def _registry(request: Request) -> ToolRegistry:
    registry = request.app.state.ai_tool_registry
    assert isinstance(registry, ToolRegistry)
    return registry


@router.post("/dpia-screening/propose")
def propose_dpia_plan(
    request: Request,
    p: Principal = Depends(require_permission("ai.plan.create")),
) -> dict[str, Any]:
    return propose_dpia_drafts(get_ctx(request), p, _registry(request))


@router.post("/dsar-search/propose")
def propose_dsar_plan(
    body: DsarSearchIn,
    request: Request,
    p: Principal = Depends(require_permission("ai.plan.create")),
) -> dict[str, Any]:
    return propose_dsar_search_plan(get_ctx(request), p, _registry(request), body.request_id)
