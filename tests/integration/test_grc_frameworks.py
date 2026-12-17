"""GRC frameworks: catalogue, mapping suggestions (unverified until approved), coverage."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import text
from tests.integration.conftest import Api

pytestmark = pytest.mark.integration

P = "/api/v1/privacy"


def _control(api: Api, h: dict[str, str], code: str, title: str, desc: str = "d") -> str:
    r = api.client.post(
        f"{P}/controls",
        headers=h,
        json={"control_code": code, "framework": "soc2", "title": title, "description": desc},
    )
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


def _activate(api: Api, h: dict[str, str], pack: str = "soc2", age: int = 365) -> dict[str, Any]:
    r = api.client.post(
        f"{P}/frameworks/builtin", headers=h, json={"pack_key": pack, "evidence_max_age_days": age}
    )
    assert r.status_code == 201, r.text
    return dict(r.json())


def _coverage(api: Api, h: dict[str, str], fid: str) -> dict[str, Any]:
    r = api.client.get(f"{P}/frameworks/{fid}/coverage", headers=h)
    assert r.status_code == 200, r.text
    return dict(r.json())


def _state(cov: dict[str, Any], ref: str) -> str:
    return str(next(x for x in cov["requirements"] if x["ref"] == ref)["state"])


@pytest.fixture
def officer(api: Api, databases: Any) -> Any:
    """A compliance officer: holds privacy.evidence.manage and grc.mapping.decide."""
    return api.provision_compliance_officer(databases, api.signup("GRC Org"))


def test_catalogue_activation_versions_and_duplicates(officer: Any, api: Api) -> None:
    h = officer.auth
    fw = _activate(api, h)
    assert fw["key"] == "soc2" and fw["version"] == "2017" and fw["requirement_count"] == 6
    dup = api.client.post(f"{P}/frameworks/builtin", headers=h, json={"pack_key": "soc2"})
    assert dup.status_code == 409
    assert (
        api.client.post(f"{P}/frameworks/builtin", headers=h, json={"pack_key": "nope"}).status_code
        == 422
    )

    custom = api.client.post(
        f"{P}/frameworks",
        headers=h,
        json={
            "key": "soc2",
            "name": "SOC 2 (next)",
            "version": "2022",
            "requirements": [{"ref": "X1", "title": "Access reviews"}],
        },
    )
    assert custom.status_code == 201, custom.text  # same key, new version is allowed
    bad = api.client.post(
        f"{P}/frameworks",
        headers=h,
        json={
            "key": "dup-ref",
            "name": "n",
            "version": "1",
            "requirements": [{"ref": "A", "title": "t"}, {"ref": "A", "title": "u"}],
        },
    )
    assert bad.status_code == 422
    retired = api.client.post(f"{P}/frameworks/{fw['id']}/retire", headers=h)
    assert retired.json()["status"] == "retired"
    assert (
        api.client.post(f"{P}/frameworks/{fw['id']}/suggest-mappings", headers=h).status_code == 409
    )


def test_suggestions_are_unverified_and_never_count_as_coverage(officer: Any, api: Api) -> None:
    h = officer.auth
    _control(api, h, "CC6.1", "Logical access controls", "Restrict logical and physical access")
    fw = _activate(api, h)
    sug = api.client.post(f"{P}/frameworks/{fw['id']}/suggest-mappings", headers=h).json()
    assert sug["created"] >= 1
    cov = _coverage(api, h, fw["id"])
    assert _state(cov, "CC6.1") == "unmapped"  # a suggestion is not a mapping
    assert next(x for x in cov["requirements"] if x["ref"] == "CC6.1")["pending_suggestions"] == 1
    assert cov["summary"]["covered"] == 0

    # Re-running does not duplicate.
    again = api.client.post(f"{P}/frameworks/{fw['id']}/suggest-mappings", headers=h).json()
    assert again["created"] == 0
    items = api.client.get(f"{P}/mappings?framework_id={fw['id']}", headers=h).json()["items"]
    assert all(m["status"] == "suggested" and m["origin"] == "ai" for m in items)


def test_only_a_human_decider_can_approve_and_reject_needs_reason(officer: Any, api: Api) -> None:
    h = officer.auth
    _control(api, h, "CC6.1", "Logical access controls")
    fw = _activate(api, h)
    api.client.post(f"{P}/frameworks/{fw['id']}/suggest-mappings", headers=h)
    mid = api.client.get(f"{P}/mappings?status=suggested", headers=h).json()["items"][0]["id"]

    employee = api.invite_and_accept(api.signup("GRC Other"), ["employee"])
    assert api.client.post(
        f"{P}/mappings/{mid}/decide", headers=employee.auth, json={"decision": "approved"}
    ).status_code in (403, 404)

    no_reason = api.client.post(
        f"{P}/mappings/{mid}/decide", headers=h, json={"decision": "rejected"}
    )
    assert no_reason.status_code == 422
    ok = api.client.post(f"{P}/mappings/{mid}/decide", headers=h, json={"decision": "approved"})
    assert ok.status_code == 200 and ok.json()["status"] == "approved"
    assert ok.json()["decided_by"] == officer.user_id
    again = api.client.post(
        f"{P}/mappings/{mid}/decide", headers=h, json={"decision": "rejected", "reason": "x"}
    )
    assert again.status_code == 409


def test_ai_principal_cannot_decide_mappings() -> None:
    import uuid

    from trust.platform.authorization.policy import HUMAN_ONLY, Principal, authorize
    from trust.shared.errors import Forbidden

    assert "grc.mapping.decide" in HUMAN_ONLY
    p = Principal(
        user_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind="ai",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset({"grc.mapping.decide", "privacy.evidence.manage"}),
        is_platform_admin=False,
        correlation_id="t",
    )
    authorize(p, "privacy.evidence.manage")
    with pytest.raises(Forbidden):
        authorize(p, "grc.mapping.decide")


def test_coverage_requires_approved_mapping_and_fresh_verified_evidence(
    officer: Any, api: Api, databases: Any
) -> None:
    h = officer.auth
    cid = _control(api, h, "CC6.1", "Logical access controls")
    fw = _activate(api, h, age=30)
    req = next(
        r
        for r in api.client.get(f"{P}/frameworks/{fw['id']}", headers=h).json()["requirements"]
        if r["ref"] == "CC6.1"
    )

    m = api.client.post(
        f"{P}/mappings",
        headers=h,
        json={
            "control_id": cid,
            "requirement_id": req["id"],
            "rationale": "Access policy implements CC6.1",
        },
    )
    assert (
        m.status_code == 201 and m.json()["status"] == "approved" and m.json()["origin"] == "human"
    )
    assert _state(_coverage(api, h, fw["id"]), "CC6.1") == "no_evidence"

    ev = api.client.post(
        f"{P}/controls/{cid}/evidence",
        headers=h,
        json={"title": "Access review Q4", "evidence_type": "system_attestation"},
    )
    assert ev.status_code in (200, 201), ev.text
    eid = ev.json()["id"]
    assert _state(_coverage(api, h, fw["id"]), "CC6.1") == "no_evidence"  # collected, not verified

    v = api.client.post(
        f"{P}/evidence/{eid}/verify", headers=h, json={"verification_notes": "checked"}
    )
    assert v.status_code == 200, v.text
    assert _state(_coverage(api, h, fw["id"]), "CC6.1") == "covered"

    # Age the verification beyond the 30-day policy: coverage turns stale (owner role bypasses RLS).
    old = datetime.now(UTC) - timedelta(days=60)
    with databases.owner.begin() as c:
        c.execute(
            text("UPDATE evidence_item SET verified_at = :t WHERE id = :i"), {"t": old, "i": eid}
        )
    assert _state(_coverage(api, h, fw["id"]), "CC6.1") == "stale"


def test_frameworks_are_tenant_isolated(officer: Any, api: Api, databases: Any) -> None:
    fw = _activate(api, officer.auth)
    other = api.provision_compliance_officer(databases, api.signup("GRC Tenant B"))
    assert api.client.get(f"{P}/frameworks", headers=other.auth).json()["items"] == []
    assert api.client.get(f"{P}/frameworks/{fw['id']}", headers=other.auth).status_code == 404
    assert (
        api.client.get(f"{P}/frameworks/{fw['id']}/coverage", headers=other.auth).status_code == 404
    )
