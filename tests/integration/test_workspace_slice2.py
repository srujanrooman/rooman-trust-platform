"""Workspace Slice 2 integration tests: cross-module dashboard aggregation, search security & RLS."""

from __future__ import annotations

from conftest import Api
from sqlalchemy import text


def test_workspace_dashboard_search_isolation_and_permissions(api: Api, databases) -> None:  # type: ignore[no-untyped-def]
    admin_a = api.signup("Workspace Org A")
    admin_b = api.signup("Workspace Org B")
    emp_a = api.invite_and_accept(admin_a, ["employee"])

    # Populate Org A records across Vendors, Contracts, Forms, Vault
    vn = api.client.post(
        "/api/v1/vendors",
        headers=admin_a.auth,
        json={
            "legal_name": "Acme Workspace Vendor Ltd",
            "display_name": "Acme Workspace",
            "contact_name": "Vendor Contact",
            "contact_email": "vendor@acme.example",
        },
    )
    assert vn.status_code == 201, vn.text
    vendor_id = vn.json()["id"]
    with databases.owner.begin() as c:
        c.execute(text("UPDATE vendor SET status = 'active' WHERE id = :id"), {"id": vendor_id})
        c.execute(
            text(
                "INSERT INTO vendor_eligibility_cache (vendor_id, tenant_id, vendor_status) "
                "VALUES (:vid, :tid, 'active')"
            ),
            {"vid": vendor_id, "tid": admin_a.tenant_id},
        )

    ct = api.client.post(
        "/api/v1/contracts",
        headers=admin_a.auth,
        json={
            "vendor_id": vendor_id,
            "title": "Master Workspace MSA",
            "contract_type": "msa",
            "body_text": "Master Services Agreement between Acme and Rooman.",
        },
    )
    assert ct.status_code == 201, ct.text

    fm = api.client.post(
        "/api/v1/forms",
        headers=admin_a.auth,
        json={
            "title": "Workspace Intake Form",
            "key": "workspace-intake",
            "schema": {
                "sections": [
                    {
                        "key": "general",
                        "title": "General",
                        "fields": [{"key": "name", "type": "text", "label": "Name"}],
                    }
                ]
            },
        },
    )
    assert fm.status_code == 201, fm.text

    vi = api.client.post(
        "/api/v1/vault/items",
        headers=admin_a.auth,
        json={
            "kind": "credential",
            "name": "Workspace API Token",
            "secret_value": "NeverExposeSecretValue!99",
        },
    )
    assert vi.status_code == 201, vi.text

    # 1. Org A admin sees accurate counts
    dash_a = api.client.get("/api/v1/workspace/dashboard", headers=admin_a.auth)
    assert dash_a.status_code == 200, dash_a.text
    body_a = dash_a.json()
    assert body_a["vendors"]["total"] == 1
    assert body_a["contracts"]["total"] == 1
    assert body_a["forms"]["total"] == 1
    assert body_a["vault"]["total_active"] == 1
    assert body_a["integrations"] is not None

    # 2. Org B admin sees 0 (strict tenant isolation + RLS)
    dash_b = api.client.get("/api/v1/workspace/dashboard", headers=admin_b.auth)
    assert dash_b.status_code == 200
    body_b = dash_b.json()
    assert body_b["vendors"]["total"] == 0
    assert body_b["contracts"]["total"] == 0
    assert body_b["forms"]["total"] == 0
    assert body_b["vault"]["total_active"] == 0

    # 3. Employee without tenant.admin or audit.read does not receive integrations or audit timeline
    dash_emp = api.client.get("/api/v1/workspace/dashboard", headers=emp_a.auth)
    assert dash_emp.status_code == 200
    assert dash_emp.json()["integrations"] is None
    assert dash_emp.json()["activity_timeline"] == []

    # 4. Global search: finds metadata by name, never matches secret values, isolated per tenant
    sr_ok = api.client.get(
        "/api/v1/workspace/search?q=Workspace&category=all", headers=admin_a.auth
    )
    assert sr_ok.status_code == 200, sr_ok.text
    titles = {it["title"] for it in sr_ok.json()["items"]}
    assert "Master Workspace MSA" in titles
    assert "Workspace Intake Form" in titles
    assert "Workspace API Token" in titles

    sr_secret = api.client.get(
        "/api/v1/workspace/search?q=NeverExposeSecretValue&category=vault",
        headers=admin_a.auth,
    )
    assert sr_secret.status_code == 200
    assert sr_secret.json()["total"] == 0

    sr_b = api.client.get(
        "/api/v1/workspace/search?q=Workspace&category=all", headers=admin_b.auth
    )
    assert sr_b.status_code == 200
    assert sr_b.json()["total"] == 0
