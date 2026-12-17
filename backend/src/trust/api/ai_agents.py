"""Vendor onboarding agent (composition layer).

The agent is deterministic in this slice: it reads verified facts about a vendor through the
vendor service (so every permission and scoping rule still applies), writes an honest
transparency envelope, and proposes a plan. It never executes anything and never decides
onboarding: document verification, approval and the risk tier stay with a human.
"""

from __future__ import annotations

import uuid
from typing import Any

from trust.modules.trust_ai import plan_service
from trust.modules.trust_ai.tools import ToolRegistry
from trust.modules.vendors import service as vendor_service
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.shared.errors import Forbidden

AGENT_KEY = "vendor_onboarding_v1"
OPEN_STATUSES = ("proposed", "approved", "executing")
REVIEWABLE = ("submitted", "in_review")
CLOSED = ("rejected", "suspended", "approved")


def _already_open(ctx: PlatformContext, p: Principal, vendor_id: uuid.UUID) -> str | None:
    for plan in plan_service.list_plans(ctx, p, limit=100):
        if plan["agent_key"] != AGENT_KEY or plan["status"] not in OPEN_STATUSES:
            continue
        if any(s["record_id"] == str(vendor_id) for s in plan["envelope"]["sources"]):
            return str(plan["id"])
    return None


def propose_vendor_onboarding(
    ctx: PlatformContext, p: Principal, registry: ToolRegistry, vendor_id: uuid.UUID
) -> dict[str, Any]:
    authorize(p, "ai.plan.create")
    if p.user_kind == "external":
        raise Forbidden("not available to vendor accounts")
    vendor = vendor_service.get_vendor(ctx, p, vendor_id)  # enforces vendor.read + tenant scope
    gaps = vendor_service.gaps(ctx, p, vendor_id)

    existing = _already_open(ctx, p, vendor_id)
    if existing:
        return {"plan": None, "existing_plan_id": existing, "message": "An open plan exists."}

    warns = 0
    if "ai.job.read" in p.permissions:
        suggestions = vendor_service.list_suggestions(ctx, p, vendor_id, None)
        warns = sum(1 for s in suggestions if s["severity"] == "warn" and s["status"] != "rejected")

    name = vendor["legal_name"]
    status = vendor["status"]
    missing = list(gaps["missing_documents"])
    expired = list(gaps["expired_documents"])
    profile = list(gaps["missing_profile_fields"])
    vid = str(vendor_id)

    sources = [
        {"ref": "vendor", "kind": "vendor", "record_id": vid},
        {"ref": "gaps", "kind": "vendor_gaps", "record_id": vid},
    ]
    verified = [{"text": f"{name} is in onboarding status '{status}'.", "source_ref": "vendor"}]
    if missing:
        verified.append(
            {"text": f"Missing mandatory documents: {', '.join(missing)}.", "source_ref": "gaps"}
        )
    if expired:
        verified.append({"text": f"Expired documents: {', '.join(expired)}.", "source_ref": "gaps"})
    if profile:
        verified.append(
            {"text": f"Missing profile fields: {', '.join(profile)}.", "source_ref": "gaps"}
        )
    inferred: list[dict[str, Any]] = []
    if warns:
        inferred.append(
            {
                "text": f"{warns} AI document finding(s) at warning level may need attention.",
                "basis": "Unreviewed AI suggestions on this vendor; not confirmed by a person.",
            }
        )

    steps: list[dict[str, Any]] = []
    if status not in CLOSED:
        steps.append(
            {
                "tool_key": "vendor.assess_risk",
                "args": {"vendor_id": vid},
                "rationale": "Record an up-to-date advisory risk assessment for the reviewer.",
            }
        )
    chase = missing + expired
    if chase and status not in CLOSED:
        steps.append(
            {
                "tool_key": "workflow.create_task",
                "args": {
                    "title": f"Chase {name} for documents: {', '.join(chase)}"[:200],
                    "description": "Raised by the vendor onboarding agent after human approval.",
                },
                "rationale": "Mandatory documents are missing or expired and block approval.",
            }
        )
    if status in REVIEWABLE:
        steps.append(
            {
                "tool_key": "workflow.create_task",
                "args": {
                    "title": f"Review onboarding submission from {name}"[:200],
                    "description": "Verify the checklist, then approve or reject. Set the tier.",
                },
                "rationale": "The vendor has submitted and is waiting for a human review.",
            }
        )
    if not steps:
        return {
            "plan": None,
            "existing_plan_id": None,
            "message": f"No agent action is useful while the vendor is '{status}'.",
        }

    envelope = {
        "understood": f"Prepare the next onboarding steps for {name} (status '{status}').",
        "sources": sources,
        "verified": verified,
        "inferred": inferred,
        "recommendation": "Approve the steps below so the reviewer starts with a fresh risk "
        "assessment and clear follow-up tasks.",
        "needs_human": [
            "Verify or reject each checklist document.",
            "Approve or reject the vendor and choose the risk tier. The agent never does this.",
        ],
    }
    plan = plan_service.create_plan(
        ctx,
        p,
        registry,
        title=f"Onboarding follow-up: {name}"[:200],
        goal=f"Move {name} through onboarding without missing documents or review steps.",
        envelope=envelope,
        steps=steps,
        agent_key=AGENT_KEY,
    )
    return {"plan": plan, "existing_plan_id": None, "message": "Plan proposed for approval."}
