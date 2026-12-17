"""HTTP entry points for AI agents (/api/v1/ai/agents/...)."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from trust.api.ai_agents import propose_vendor_onboarding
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
