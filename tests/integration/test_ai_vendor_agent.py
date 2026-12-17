"""Vendor onboarding agent: facts in, approval-gated plan out, humans keep every decision."""

from __future__ import annotations

from typing import Any

import pytest
from tests.integration.conftest import Api

pytestmark = pytest.mark.integration

PROPOSE = "/api/v1/ai/agents/vendor-onboarding/propose"


def _vendor(api: Api, headers: dict[str, str], name: str = "Nimbus Hosting Pvt Ltd") -> str:
    r = api.client.post(
        "/api/v1/vendors",
        headers=headers,
        json={
            "legal_name": name,
            "category": "Cloud",
            "country": "IN",
            "contact_name": "Priya Nair",
            "contact_email": "priya@nimbus.example",
        },
    )
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


def _propose(api: Api, headers: dict[str, str], vendor_id: str) -> Any:
    return api.client.post(PROPOSE, headers=headers, json={"vendor_id": vendor_id})


def test_agent_proposes_grounded_plan_and_executes_nothing(api: Api) -> None:
    owner = api.signup("Agent Propose")
    vid = _vendor(api, owner.auth)
    r = _propose(api, owner.auth, vid)
    assert r.status_code == 200, r.text
    plan = r.json()["plan"]
    assert plan["status"] == "proposed"
    assert plan["proposed_by_kind"] == "ai" and plan["agent_key"] == "vendor_onboarding_v1"
    assert [s["tool_key"] for s in plan["steps"]][0] == "vendor.assess_risk"
    env = plan["envelope"]
    refs = {s["ref"] for s in env["sources"]}
    assert env["verified"] and all(c["source_ref"] in refs for c in env["verified"])
    assert any("approve or reject the vendor" in n.lower() for n in env["needs_human"])

    # Nothing happened yet.
    assert api.client.get("/api/v1/workflow/tasks", headers=owner.auth).json()["items"] == []


def test_second_proposal_returns_the_open_plan(api: Api) -> None:
    owner = api.signup("Agent Dedupe")
    vid = _vendor(api, owner.auth)
    first = _propose(api, owner.auth, vid).json()["plan"]
    again = _propose(api, owner.auth, vid).json()
    assert again["plan"] is None and again["existing_plan_id"] == first["id"]


def test_approved_plan_runs_but_never_decides_onboarding(api: Api) -> None:
    owner = api.signup("Agent Execute")
    vid = _vendor(api, owner.auth)
    pid = _propose(api, owner.auth, vid).json()["plan"]["id"]
    assert (
        api.client.post(f"/api/v1/ai/plans/{pid}/approve", headers=owner.auth, json={}).status_code
        == 200
    )
    done = api.client.post(f"/api/v1/ai/plans/{pid}/execute", headers=owner.auth, json={}).json()
    assert done["status"] == "verified", done
    risk_step = done["steps"][0]
    assert risk_step["verified"] is True and risk_step["result"]["advisory"] is True

    tasks = api.client.get("/api/v1/workflow/tasks", headers=owner.auth).json()["items"]
    assert any("Chase" in t["title"] for t in tasks)

    vendor = api.client.get(f"/api/v1/vendors/{vid}", headers=owner.auth).json()
    assert vendor["risk_tier"] is None  # the agent never sets the approved tier
    assert vendor["status"] not in ("approved", "rejected")


def test_agent_is_tenant_scoped_and_permission_gated(api: Api) -> None:
    a = api.signup("Agent Tenant A")
    b = api.signup("Agent Tenant B")
    vid = _vendor(api, a.auth)
    assert _propose(api, b.auth, vid).status_code == 404
    employee = api.invite_and_accept(a, ["employee"])
    assert _propose(api, employee.auth, vid).status_code == 403


def test_registry_exposes_no_decision_tools(api: Api) -> None:
    owner = api.signup("Agent Tools")
    keys = {
        t["key"] for t in api.client.get("/api/v1/ai/tools", headers=owner.auth).json()["items"]
    }
    assert {"vendor.assess_risk", "workflow.create_task"} <= keys
    assert not any(k.endswith((".approve", ".reject", ".reveal", ".delete", ".send")) for k in keys)
