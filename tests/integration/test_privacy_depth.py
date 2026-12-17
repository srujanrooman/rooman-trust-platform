"""Privacy depth: incidents with a notification clock, DPIAs, and the two privacy agents."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from tests.integration.conftest import Api

pytestmark = pytest.mark.integration

P = "/api/v1/privacy"
AGENTS = "/api/v1/ai/agents"


@pytest.fixture
def officer(api: Api, databases: Any) -> Any:
    return api.provision_compliance_officer(databases, api.signup("Privacy Depth Org"))


def _record(api: Api, h: dict[str, str], key: str, **over: Any) -> str:
    body: dict[str, Any] = {
        "record_key": key,
        "name": f"Processing {key}",
        "purpose": "Run the business",
        "lawful_basis": "contract",
        "data_categories": ["name", "email"],
        "data_subjects": ["customers"],
        "data_classification": "internal",
        "owner_department": "Ops",
        "status": "active",
    }
    body.update(over)
    r = api.client.post(f"{P}/processing-records", headers=h, json=body)
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


def _incident(api: Api, h: dict[str, str], **over: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "title": "Laptop lost",
        "description": "Unencrypted laptop",
        "severity": "high",
    }
    body.update(over)
    r = api.client.post(f"{P}/incidents", headers=h, json=body)
    assert r.status_code == 201, r.text
    return dict(r.json())


# ----------------------------------------------------------------------------- incidents


def test_incident_lifecycle_with_clock_and_human_decision(officer: Any, api: Api) -> None:
    h = officer.auth
    inc = _incident(api, h)
    assert inc["status"] == "reported" and inc["overdue"] is False
    assert 70 < inc["hours_remaining"] <= 72

    iid = inc["id"]
    # Cannot decide before assessing, cannot mark notified before deciding.
    d = {"notification_required": True, "reason": "Personal data of 40 people exposed"}
    assert (
        api.client.post(f"{P}/incidents/{iid}/decide-notification", headers=h, json=d).status_code
        == 409
    )
    a = api.client.post(
        f"{P}/incidents/{iid}/assess",
        headers=h,
        json={"affected_subjects_estimate": 40, "data_categories": ["email"]},
    )
    assert a.status_code == 200 and a.json()["status"] == "assessing"
    assert (
        api.client.post(
            f"{P}/incidents/{iid}/decide-notification",
            headers=h,
            json={"notification_required": True, "reason": ""},
        ).status_code
        == 422
    )
    dec = api.client.post(f"{P}/incidents/{iid}/decide-notification", headers=h, json=d)
    assert dec.status_code == 200 and dec.json()["status"] == "notification_required"
    assert dec.json()["decision_by"] == officer.user_id

    when = datetime.now(UTC).isoformat()
    assert (
        api.client.post(f"{P}/incidents/{iid}/close", headers=h).status_code == 409
    )  # not yet notified
    n = api.client.post(
        f"{P}/incidents/{iid}/mark-notified",
        headers=h,
        json={"notified_at": when, "reference": "REG-2027-1"},
    )
    assert (
        n.status_code == 200
        and n.json()["status"] == "notified"
        and n.json()["late_notification"] is False
    )
    assert api.client.post(f"{P}/incidents/{iid}/close", headers=h).json()["status"] == "closed"


def test_overdue_clock_and_late_notification(officer: Any, api: Api) -> None:
    h = officer.auth
    old = (datetime.now(UTC) - timedelta(hours=100)).isoformat()
    inc = _incident(api, h, detected_at=old)
    assert inc["overdue"] is True and inc["hours_remaining"] < 0
    iid = inc["id"]
    api.client.post(f"{P}/incidents/{iid}/assess", headers=h, json={})
    api.client.post(
        f"{P}/incidents/{iid}/decide-notification",
        headers=h,
        json={"notification_required": True, "reason": "exposed"},
    )
    n = api.client.post(
        f"{P}/incidents/{iid}/mark-notified",
        headers=h,
        json={"notified_at": datetime.now(UTC).isoformat(), "reference": "R1"},
    ).json()
    assert n["late_notification"] is True and n["overdue"] is False


def test_incident_validation_and_isolation(officer: Any, api: Api, databases: Any) -> None:
    h = officer.auth
    future = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    bad = api.client.post(
        f"{P}/incidents",
        headers=h,
        json={"title": "x", "description": "y", "severity": "high", "detected_at": future},
    )
    assert bad.status_code == 422
    inc = _incident(api, h)
    other = api.provision_compliance_officer(databases, api.signup("Privacy Depth B"))
    assert api.client.get(f"{P}/incidents/{inc['id']}", headers=other.auth).status_code == 404
    assert api.client.get(f"{P}/incidents", headers=other.auth).json()["items"] == []
    employee = api.invite_and_accept(api.signup("Privacy Depth C"), ["employee"])
    assert (
        api.client.post(
            f"{P}/incidents",
            headers=employee.auth,
            json={"title": "t", "description": "d", "severity": "low"},
        ).status_code
        == 403
    )


def test_ai_principal_cannot_sign_privacy_decisions() -> None:
    from trust.platform.authorization.policy import HUMAN_ONLY, Principal, authorize
    from trust.shared.errors import Forbidden

    assert "privacy.decision.sign" in HUMAN_ONLY
    p = Principal(
        user_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind="ai",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset({"privacy.decision.sign", "privacy.dpia.manage"}),
        is_platform_admin=False,
        correlation_id="t",
    )
    authorize(p, "privacy.dpia.manage")
    with pytest.raises(Forbidden):
        authorize(p, "privacy.decision.sign")


# ----------------------------------------------------------------------------- DPIA


def test_screening_flags_sensitive_records_only(officer: Any, api: Api) -> None:
    h = officer.auth
    plain = _record(api, h, "plain")
    risky = _record(
        api, h, "risky", data_categories=["health records", "email"], cross_border_transfer=True
    )
    items = {
        i["record_id"]: i for i in api.client.get(f"{P}/dpias/screening", headers=h).json()["items"]
    }
    assert items[plain]["likely_required"] is False
    assert items[risky]["likely_required"] is True
    assert {t["trigger"] for t in items[risky]["triggers"]} >= {
        "sensitive_categories",
        "cross_border_transfer",
    }


def test_dpia_flow_needs_human_completion_and_signature(officer: Any, api: Api) -> None:
    h = officer.auth
    rid = _record(api, h, "risky", data_categories=["biometric"], data_subjects=["children"])
    d = api.client.post(f"{P}/dpias", headers=h, json={"processing_record_id": rid})
    assert d.status_code == 201 and d.json()["status"] == "draft" and d.json()["origin"] == "human"
    did = d.json()["id"]
    assert (
        api.client.post(f"{P}/dpias", headers=h, json={"processing_record_id": rid}).status_code
        == 409
    )
    assert api.client.post(f"{P}/dpias/{did}/submit", headers=h).status_code == 422  # incomplete

    u = api.client.patch(
        f"{P}/dpias/{did}",
        headers=h,
        json={
            "risks": [
                {
                    "risk": "Template theft",
                    "likelihood": "low",
                    "severity": "high",
                    "mitigation": "Encrypt templates",
                }
            ],
            "residual_risk": "low",
            "conclusion": "Acceptable with encryption",
        },
    )
    assert u.status_code == 200
    assert (
        api.client.patch(
            f"{P}/dpias/{did}",
            headers=h,
            json={
                "risks": [{"risk": "x", "likelihood": "bad", "severity": "low", "mitigation": "m"}]
            },
        ).status_code
        == 422
    )
    assert api.client.post(f"{P}/dpias/{did}/submit", headers=h).json()["status"] == "submitted"
    assert (
        api.client.patch(f"{P}/dpias/{did}", headers=h, json={"conclusion": "edit"}).status_code
        == 409
    )
    assert (
        api.client.post(
            f"{P}/dpias/{did}/decide", headers=h, json={"decision": "rejected"}
        ).status_code
        == 422
    )
    ok = api.client.post(f"{P}/dpias/{did}/decide", headers=h, json={"decision": "approved"})
    assert ok.status_code == 200 and ok.json()["decided_by"] == officer.user_id


# ----------------------------------------------------------------------------- agents


def _run_plan(api: Api, h: dict[str, str], pid: str) -> dict[str, Any]:
    assert api.client.post(f"/api/v1/ai/plans/{pid}/approve", headers=h, json={}).status_code == 200
    r = api.client.post(f"/api/v1/ai/plans/{pid}/execute", headers=h, json={})
    assert r.status_code == 200, r.text
    return dict(r.json())


def test_dpia_agent_drafts_only_for_flagged_records_and_a_human_finishes(
    officer: Any, api: Api
) -> None:
    h = officer.auth
    _record(api, h, "plain")
    risky = _record(api, h, "risky", data_categories=["financial data"], cross_border_transfer=True)
    r = api.client.post(f"{AGENTS}/dpia-screening/propose", headers=h, json={})
    assert r.status_code == 200, r.text
    plan = r.json()["plan"]
    assert plan["agent_key"] == "dpia_screening_v1" and plan["proposed_by_kind"] == "ai"
    assert [s["args"]["processing_record_id"] for s in plan["steps"]] == [risky]
    assert api.client.get(f"{P}/dpias", headers=h).json()["items"] == []  # nothing yet

    again = api.client.post(f"{AGENTS}/dpia-screening/propose", headers=h, json={}).json()
    assert again["plan"] is None and again["existing_plan_id"] == plan["id"]

    done = _run_plan(api, h, plan["id"])
    assert done["status"] == "verified"
    drafts = api.client.get(f"{P}/dpias", headers=h).json()["items"]
    assert len(drafts) == 1 and drafts[0]["origin"] == "ai" and drafts[0]["status"] == "draft"
    assert drafts[0]["risks"] == [] and drafts[0]["decided_by"] is None
    # With a draft open there is nothing left to propose.
    assert (
        api.client.post(f"{AGENTS}/dpia-screening/propose", headers=h, json={}).json()["plan"]
        is None
    )


def _dsar(api: Api, h: dict[str, str], number: str, kind: str, verify: bool) -> str:
    r = api.client.post(
        f"{P}/requests",
        headers=h,
        json={
            "request_number": number,
            "kind": kind,
            "subject_ref": f"subject:{number.lower()}",
            "due_at": (datetime.now(UTC) + timedelta(days=30)).isoformat(),
        },
    )
    assert r.status_code == 201, r.text
    rid = str(r.json()["id"])
    if verify:
        v = api.client.post(
            f"{P}/requests/{rid}/verify-identity",
            headers=h,
            json={"verification_method": "email_link"},
        )
        assert v.status_code == 200, v.text
    return rid


def test_dsar_agent_waits_for_identity_and_never_proposes_deletion(officer: Any, api: Api) -> None:
    h = officer.auth
    _record(api, h, "crm")
    _record(api, h, "hr", owner_department="People")

    unverified = _dsar(api, h, "DSAR-1", "erasure", verify=False)
    p1 = api.client.post(
        f"{AGENTS}/dsar-search/propose", headers=h, json={"request_id": unverified}
    ).json()["plan"]
    titles = [s["args"]["title"] for s in p1["steps"]]
    assert any("verify the requester's identity" in t for t in titles)
    assert not any("search" in t for t in titles)  # no searching before identity is verified

    verified = _dsar(api, h, "DSAR-2", "erasure", verify=True)
    p2 = api.client.post(
        f"{AGENTS}/dsar-search/propose", headers=h, json={"request_id": verified}
    ).json()["plan"]
    titles = [s["args"]["title"] for s in p2["steps"]]
    assert sum("search" in t for t in titles) == 2
    assert any("legal holds and retention before any deletion" in t for t in titles)
    assert not any(w in t.lower() for t in titles for w in ("delete ", "erase "))
    assert any("Deletion is not part of this plan" in n for n in p2["envelope"]["needs_human"])
    assert all(s["tool_key"] == "workflow.create_task" for s in p2["steps"])
    assert p2["steps"][0]["args"].get("due_at")  # inherits the request deadline

    done = _run_plan(api, h, p2["id"])
    assert done["status"] == "verified"
    tasks = api.client.get("/api/v1/workflow/tasks", headers=h).json()["items"]
    assert sum("DSAR-2" in t["title"] for t in tasks) == 3


def test_dsar_agent_scoped_to_tenant(officer: Any, api: Api, databases: Any) -> None:
    rid = _dsar(api, officer.auth, "DSAR-9", "access", verify=True)
    other = api.provision_compliance_officer(databases, api.signup("Privacy Depth Z"))
    r = api.client.post(
        f"{AGENTS}/dsar-search/propose", headers=other.auth, json={"request_id": rid}
    )
    assert r.status_code == 404
