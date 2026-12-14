"""Vendors Slice 3 integration tests: lifecycle, due diligence, risk engine, remediations, incidents & RLS."""

from __future__ import annotations

from conftest import Api


def test_vendors_slice3_enterprise_risk_and_isolation(api: Api) -> None:
    admin_a = api.signup("Vendors Slice3 Org A")
    admin_b = api.signup("Vendors Slice3 Org B")

    # 1. Create vendor + duplicate detection
    v_res = api.client.post(
        "/api/v1/vendors",
        headers=admin_a.auth,
        json={
            "legal_name": "Nimbus Cloud Hosting Pvt Ltd",
            "category": "Cloud",
            "country": "IN",
            "contact_name": "Priya Nair",
            "contact_email": "priya@nimbus.example",
        },
    )
    assert v_res.status_code == 201, v_res.text
    vendor_id = v_res.json()["id"]

    dup = api.client.get(
        "/api/v1/vendors/duplicates?legal_name=nimbus%20cloud%20hosting%20pvt%20ltd",
        headers=admin_a.auth,
    )
    assert dup.status_code == 200
    assert len(dup.json()["duplicates"]) == 1

    # 2. Bulk CSV import & formula-safe CSV export
    imp = api.client.post(
        "/api/v1/vendors/import",
        headers=admin_a.auth,
        json={
            "csv_text": (
                "legal_name,contact_name,contact_email,category,country\n"
                "Nimbus Cloud Hosting Pvt Ltd,Priya,priya@nimbus.example,Cloud,IN\n"
                "=EVIL(),Bob,bob@evil.example,IT,IN\n"
                "BadRowOnlyName,,not-an-email,IT,IN\n"
            )
        },
    )
    assert imp.status_code == 200, imp.text
    assert imp.json()["imported"] == 1
    assert imp.json()["skipped_duplicates"] == 1
    assert len(imp.json()["errors"]) == 1

    exp = api.client.get("/api/v1/vendors/export", headers=admin_a.auth)
    assert exp.status_code == 200
    assert "'=EVIL()" in exp.text

    # 3. Due diligence assessment (reusing Rooman Forms)
    frm = api.client.post(
        "/api/v1/forms",
        headers=admin_a.auth,
        json={
            "title": "Vendor Security DDQ",
            "key": "vendor-sec-ddq",
            "schema": {
                "sections": [
                    {
                        "key": "sec",
                        "title": "Security",
                        "fields": [{"key": "soc2", "type": "text", "label": "SOC2 Status"}],
                    }
                ]
            },
        },
    )
    assert frm.status_code == 201
    form_id = frm.json()["id"]

    dd = api.client.post(
        f"/api/v1/vendors/{vendor_id}/assessments",
        headers=admin_a.auth,
        json={"domain": "security", "title": "Annual Security DDQ", "form_id": form_id},
    )
    assert dd.status_code == 201, dd.text
    dd_id = dd.json()["id"]
    rev = api.client.post(
        f"/api/v1/vendors/{vendor_id}/assessments/{dd_id}/review",
        headers=admin_a.auth,
        json={"decision": "reassess", "comment": "Need updated SOC2"},
    )
    assert rev.status_code == 200
    assert rev.json()["version_no"] == 2

    # 4. Configurable risk weights, inherent vs residual risk with remediation credit, & risk acceptance
    cfg = api.client.put(
        "/api/v1/vendors/risk-config",
        headers=admin_a.auth,
        json={
            "security_weight": 0.40,
            "privacy_weight": 0.20,
            "legal_weight": 0.15,
            "financial_weight": 0.15,
            "operational_weight": 0.10,
        },
    )
    assert cfg.status_code == 200

    rem = api.client.post(
        f"/api/v1/vendors/{vendor_id}/remediations",
        headers=admin_a.auth,
        json={"title": "Enable MFA on vendor portal", "severity": "high"},
    )
    assert rem.status_code == 201
    rem_id = rem.json()["id"]
    assert (
        api.client.patch(
            f"/api/v1/vendors/{vendor_id}/remediations/{rem_id}",
            headers=admin_a.auth,
            json={"status": "mitigated", "mitigation_note": "MFA enforced"},
        ).status_code
        == 200
    )

    ra = api.client.post(
        f"/api/v1/vendors/{vendor_id}/enterprise-risk",
        headers=admin_a.auth,
        json={
            "likelihood": 4,
            "impact": 4,
            "category_scores": {
                "security": 80,
                "privacy": 60,
                "legal": 40,
                "financial": 30,
                "operational": 40,
            },
        },
    )
    assert ra.status_code == 200, ra.text
    assert ra.json()["residual_score"] == ra.json()["inherent_score"] - 5

    acc = api.client.post(
        f"/api/v1/vendors/{vendor_id}/risk-accept",
        headers=admin_a.auth,
        json={
            "assessment_id": ra.json()["id"],
            "justification": "Compensating controls verified by CISO.",
        },
    )
    assert acc.status_code == 200

    # 5. Contacts, Incidents, Timeline, Offboarding & Cross-tenant RLS Isolation
    c_add = api.client.post(
        f"/api/v1/vendors/{vendor_id}/contacts",
        headers=admin_a.auth,
        json={"name": "SecOps Lead", "email": "secops@nimbus.example"},
    )
    assert c_add.status_code == 201
    inc = api.client.post(
        f"/api/v1/vendors/{vendor_id}/incidents",
        headers=admin_a.auth,
        json={"title": "TLS cert expiry", "severity": "high", "sla_breach": True},
    )
    assert inc.status_code == 201

    assert (
        api.client.post(
            f"/api/v1/vendors/{vendor_id}/offboard",
            headers=admin_a.auth,
            json={"reason": "Contract ended cleanly"},
        ).status_code
        == 200
    )
    tl = api.client.get(f"/api/v1/vendors/{vendor_id}/timeline", headers=admin_a.auth)
    assert tl.status_code == 200
    assert len(tl.json()["items"]) >= 3

    # Org B cannot access Org A's vendor or sub-resources
    assert (
        api.client.get(f"/api/v1/vendors/{vendor_id}/assessments", headers=admin_b.auth).status_code
        == 404
    )
    assert (
        api.client.get(
            f"/api/v1/vendors/{vendor_id}/remediations", headers=admin_b.auth
        ).status_code
        == 404
    )
    assert (
        api.client.get(f"/api/v1/vendors/{vendor_id}/incidents", headers=admin_b.auth).status_code
        == 404
    )
