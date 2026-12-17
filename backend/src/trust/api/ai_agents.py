"""Vendor onboarding agent (composition layer).

The agent is deterministic in this slice: it reads verified facts about a vendor through the
vendor service (so every permission and scoping rule still applies), writes an honest
transparency envelope, and proposes a plan. It never executes anything and never decides
onboarding: document verification, approval and the risk tier stay with a human.
"""

from __future__ import annotations

import uuid
from typing import Any

from trust.modules.privacy_compliance import dpia as privacy_dpia
from trust.modules.privacy_compliance import dsar, holds, inventory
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


def _already_open(
    ctx: PlatformContext, p: Principal, subject_id: uuid.UUID, agent_key: str = AGENT_KEY
) -> str | None:
    for plan in plan_service.list_plans(ctx, p, limit=100):
        if plan["agent_key"] != agent_key or plan["status"] not in OPEN_STATUSES:
            continue
        if any(s["record_id"] == str(subject_id) for s in plan["envelope"]["sources"]):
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


# --------------------------------------------------------------------------- privacy agents

DPIA_AGENT_KEY = "dpia_screening_v1"
DSAR_AGENT_KEY = "dsar_search_plan_v1"
MAX_AGENT_STEPS = 15
DSAR_TERMINAL = ("fulfilled", "partially_fulfilled", "rejected", "closed")
_NO_RESULT = {"plan": None, "existing_plan_id": None}


def propose_dpia_drafts(
    ctx: PlatformContext, p: Principal, registry: ToolRegistry
) -> dict[str, Any]:
    """Screen processing records and propose empty DPIA drafts for those that need one."""
    authorize(p, "ai.plan.create")
    if p.user_kind == "external":
        raise Forbidden("not available to vendor accounts")
    existing = _already_open(ctx, p, p.tenant_id, DPIA_AGENT_KEY)
    if existing:
        return {"plan": None, "existing_plan_id": existing, "message": "An open plan exists."}
    report = privacy_dpia.screening_report(ctx, p)
    todo = [
        r
        for r in report
        if r["likely_required"] and not r["open_dpia_id"] and not r["approved_dpia_id"]
    ]
    if not todo:
        return {**_NO_RESULT, "message": "No processing record needs a new DPIA draft."}
    chosen = todo[:MAX_AGENT_STEPS]
    verified = [
        {
            "text": f"'{r['name']}' triggers: {', '.join(t['trigger'] for t in r['triggers'])}.",
            "source_ref": "screening",
        }
        for r in chosen
    ]
    if len(todo) > len(chosen):
        verified.append(
            {
                "text": f"{len(todo) - len(chosen)} more records also look like they need a DPIA.",
                "source_ref": "screening",
            }
        )
    plan = plan_service.create_plan(
        ctx,
        p,
        registry,
        title="Draft DPIAs for high-risk processing",
        goal="Make sure processing that looks high-risk has an impact assessment in progress.",
        envelope={
            "understood": "Find processing records that look like they need a DPIA and draft them.",
            "sources": [
                {
                    "ref": "screening",
                    "kind": "dpia_screening",
                    "record_id": str(p.tenant_id),
                    "version": privacy_dpia.SCREEN_VERSION,
                }
            ],
            "verified": verified,
            "inferred": [
                {
                    "text": "These records probably need a DPIA.",
                    "basis": "Rule-based screening of recorded categories, subjects and transfers; "
                    "it is a prompt for review, not a legal determination.",
                }
            ],
            "recommendation": "Approve to create empty drafts; the assessment itself is human work.",
            "needs_human": [
                "Complete the risks, mitigations and conclusion in each draft.",
                "Submit each DPIA and have a compliance officer approve or reject it.",
            ],
        },
        steps=[
            {
                "tool_key": "privacy.draft_dpia",
                "args": {"processing_record_id": r["record_id"]},
                "rationale": f"Screening flagged '{r['name']}'.",
            }
            for r in chosen
        ],
        agent_key=DPIA_AGENT_KEY,
    )
    return {"plan": plan, "existing_plan_id": None, "message": "Plan proposed for approval."}


def propose_dsar_search_plan(
    ctx: PlatformContext, p: Principal, registry: ToolRegistry, request_id: uuid.UUID
) -> dict[str, Any]:
    """Plan where to look for a data subject's data. Never proposes deleting anything."""
    authorize(p, "ai.plan.create")
    if p.user_kind == "external":
        raise Forbidden("not available to vendor accounts")
    req = dsar.get_privacy_request(ctx, p, request_id=request_id)
    existing = _already_open(ctx, p, request_id, DSAR_AGENT_KEY)
    if existing:
        return {"plan": None, "existing_plan_id": existing, "message": "An open plan exists."}
    if req["status"] in DSAR_TERMINAL:
        return {**_NO_RESULT, "message": f"The request is already '{req['status']}'."}

    number, kind = req["request_number"], req["kind"]
    sources = [{"ref": "request", "kind": "privacy_request", "record_id": str(request_id)}]
    verified = [
        {
            "text": f"Request {number} is a {kind} request in status '{req['status']}'.",
            "source_ref": "request",
        }
    ]
    needs_human = ["Run each search yourself and record what was found on the request."]
    steps: list[dict[str, Any]] = []
    due = req.get("due_at")

    def task(title: str, desc: str) -> dict[str, Any]:
        args: dict[str, Any] = {"title": title[:200], "description": desc}
        if due:
            args["due_at"] = due
        return {"tool_key": "workflow.create_task", "args": args, "rationale": desc[:300]}

    if req["status"] == "received":
        verified.append(
            {"text": "The requester's identity has not been verified yet.", "source_ref": "request"}
        )
        needs_human.append("Verify identity first; no data search is proposed before that.")
        steps.append(
            task(
                f"DSAR {number}: verify the requester's identity",
                "No search starts until identity is verified.",
            )
        )
    else:
        records = inventory.list_processing_records(ctx, p, status="active", limit=200)
        sources.append(
            {"ref": "inventory", "kind": "processing_inventory", "record_id": str(p.tenant_id)}
        )
        verified.append(
            {
                "text": f"{len(records)} active processing records are on file.",
                "source_ref": "inventory",
            }
        )
        for r in records[: MAX_AGENT_STEPS - 1]:
            steps.append(
                task(
                    f"DSAR {number}: search '{r['name']}' ({r['owner_department']})",
                    f"Look for the data subject's data in '{r['name']}'. "
                    f"Categories: {', '.join(r['data_categories'][:8]) or 'n/a'}.",
                )
            )
        if len(records) > MAX_AGENT_STEPS - 1:
            verified.append(
                {
                    "text": f"The plan covers the first {MAX_AGENT_STEPS - 1} of "
                    f"{len(records)} records; add tasks for the rest by hand.",
                    "source_ref": "inventory",
                }
            )
    if kind == "erasure":
        active = holds.list_legal_holds(ctx, p, status="active", limit=200)
        sources.append({"ref": "holds", "kind": "legal_holds", "record_id": str(p.tenant_id)})
        verified.append(
            {
                "text": f"{len(active)} legal hold(s) are active; "
                f"request flagged hold-blocked: {bool(req['legal_hold_blocked'])}.",
                "source_ref": "holds",
            }
        )
        needs_human.append(
            "Deletion is not part of this plan. Any erasure must go through a deletion "
            "assessment that checks legal holds and retention rules."
        )
        steps.append(
            task(
                f"DSAR {number}: check legal holds and retention before any deletion",
                "Confirm no legal hold or retention rule blocks erasure of this subject's data.",
            )
        )
    if not steps:
        return {**_NO_RESULT, "message": "No searches to propose: no active processing records."}
    plan = plan_service.create_plan(
        ctx,
        p,
        registry,
        title=f"Search plan for request {number}"[:200],
        goal=f"Find where data for request {number} may be held, without deleting anything.",
        envelope={
            "understood": f"Prepare a search plan for {kind} request {number}.",
            "sources": sources,
            "verified": verified,
            "inferred": [],
            "recommendation": "Approve to create the search tasks for your team.",
            "needs_human": needs_human,
        },
        steps=steps,
        agent_key=DSAR_AGENT_KEY,
    )
    return {"plan": plan, "existing_plan_id": None, "message": "Plan proposed for approval."}
