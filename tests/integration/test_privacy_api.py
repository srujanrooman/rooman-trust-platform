"""Integration tests for Step 19 Checkpoint 4.10 Privacy & Compliance HTTP API."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from tests.integration.conftest import PASSWORD, Account

pytestmark = pytest.mark.integration


def _grant_compliance_officer(databases, account: Account) -> None:  # type: ignore[no-untyped-def]
    with databases.owner.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO membership_role (membership_id, role_id, tenant_id)
                SELECT m.id, r.id, m.tenant_id
                FROM membership m
                JOIN role r ON r.tenant_id IS NULL AND r.key = 'compliance_officer'
                WHERE m.user_id = :u AND m.tenant_id = :t
                ON CONFLICT DO NOTHING
                """
            ),
            {"u": uuid.UUID(account.user_id), "t": uuid.UUID(account.tenant_id)},
        )


def _invite_external_vendor(api, admin: Account, email: str) -> Account:  # type: ignore[no-untyped-def]
    vr = api.client.post(
        "/api/v1/vendors",
        headers=admin.auth,
        json={
            "legal_name": "Privacy Ext Vendor",
            "category": "IT Services",
            "country": "in",
            "contact_name": "Vera",
            "contact_email": email,
        },
    )
    assert vr.status_code == 201, vr.text
    vid = vr.json()["id"]
    assert api.client.post(f"/api/v1/vendors/{vid}/invite", headers=admin.auth).status_code == 200
    vc = api.new_client()
    vacc = vc.post(
        "/api/v1/invitations/accept",
        json={
            "token": api.last_link_token(email),
            "display_name": "Vera",
            "password": PASSWORD,
        },
    )
    assert vacc.status_code == 200, vacc.text
    tok = vacc.json()["access_token"]
    me = vc.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"}).json()
    return Account(email, PASSWORD, tok, vacc.json()["tenant_id"], me["user"]["id"])


def test_privacy_api_end_to_end_rbac_uploads_and_isolation(api, databases) -> None:  # type: ignore[no-untyped-def]
    # Unauthenticated request -> 401 problem+json.
    unauth = api.client.get("/api/v1/privacy/requests")
    assert unauth.status_code == 401
    assert unauth.headers["content-type"].startswith("application/problem+json")

    # Tenant A: tenant_admin signs up, invites compliance_officer (seeded role), auditor, and external_vendor.
    admin_a = api.signup(org="Privacy Org A")
    co_a = api.invite_and_accept(admin_a, ["auditor"])
    _grant_compliance_officer(databases, co_a)
    auditor_a = api.invite_and_accept(admin_a, ["auditor"])
    ext_a = _invite_external_vendor(api, admin_a, f"ext-{uuid.uuid4().hex[:8]}@example.com")

    # Tenant B: separate tenant for RLS isolation checks.
    admin_b = api.signup(org="Privacy Org B")
    co_b = api.invite_and_accept(admin_b, ["auditor"])
    _grant_compliance_officer(databases, co_b)

    # 1. External vendor denied all privacy endpoints.
    for method, path in (
        ("GET", "/api/v1/privacy/requests"),
        ("GET", "/api/v1/privacy/legal-holds"),
        ("GET", "/api/v1/privacy/retention-rules"),
        ("GET", "/api/v1/privacy/processing-records"),
        ("GET", "/api/v1/privacy/controls"),
        ("GET", "/api/v1/privacy/deletion-assessments"),
    ):
        r = api.client.request(method, path, headers=ext_a.auth)
        assert r.status_code == 403, f"expected 403 for external on {path}, got {r.status_code}"

    # 2. Auditor can read, denied writes.
    assert api.client.get("/api/v1/privacy/controls", headers=auditor_a.auth).status_code == 200
    assert (
        api.client.post(
            "/api/v1/privacy/controls",
            headers=auditor_a.auth,
            json={
                "control_code": "AUD-1",
                "framework": "GDPR",
                "title": "T",
                "description": "D",
            },
        ).status_code
        == 403
    )

    # 3. tenant_admin has privacy.read & privacy.request.manage, denied hold/retention/inventory/evidence writes.
    assert (
        api.client.post(
            "/api/v1/privacy/legal-holds",
            headers=admin_a.auth,
            json={
                "hold_code": "ADM-LH",
                "scope_module": "vendors",
                "reason_code": "LITIGATION",
                "reason": "Denied",
            },
        ).status_code
        == 403
    )

    # 4. Retention rules: create -> activate (rejects caller effective_from) -> retire.
    r_rule = api.client.post(
        "/api/v1/privacy/retention-rules",
        headers=co_a.auth,
        json={
            "rule_key": "API-RET-1",
            "module_scope": "all",
            "data_class": "vendor_pii",
            "anchor_event": "owner_adapter_lifecycle",
            "retention_days": 365,
            "action": "delete",
            "priority": 100,
        },
    )
    assert r_rule.status_code == 201, r_rule.text
    rule_id = r_rule.json()["id"]

    # Supplying effective_from on activate -> 422.
    bad_act = api.client.post(
        f"/api/v1/privacy/retention-rules/{rule_id}/activate",
        headers=co_a.auth,
        json={"effective_from": "2020-01-01T00:00:00Z"},
    )
    assert bad_act.status_code == 422

    ok_act = api.client.post(
        f"/api/v1/privacy/retention-rules/{rule_id}/activate",
        headers=co_a.auth,
    )
    assert ok_act.status_code == 200, ok_act.text
    assert ok_act.json()["status"] == "active"

    # 5. Processing inventory: create -> patch -> list with filter.
    r_ropa = api.client.post(
        "/api/v1/privacy/processing-records",
        headers=co_a.auth,
        json={
            "record_key": "ROPA-API-1",
            "name": "Vendor Onboarding",
            "purpose": "Risk assessment",
            "lawful_basis": "contract",
            "data_categories": ["contact_email"],
            "data_subjects": ["vendor_contacts"],
            "data_classification": "confidential",
            "owner_department": "Procurement",
            "retention_rule_id": rule_id,
        },
    )
    assert r_ropa.status_code == 201, r_ropa.text
    ropa_id = r_ropa.json()["id"]
    assert (
        api.client.patch(
            f"/api/v1/privacy/processing-records/{ropa_id}",
            headers=co_a.auth,
            json={"status": "active"},
        ).json()["status"]
        == "active"
    )
    assert (
        len(
            api.client.get(
                "/api/v1/privacy/processing-records?status=active",
                headers=auditor_a.auth,
            ).json()["items"]
        )
        == 1
    )

    # 6. Deletion assessments: dry_run=false rejected (422); valid deferred plan -> 201 awaiting_owner_consumer.
    bad_assess = api.client.post(
        "/api/v1/privacy/deletion-assessments",
        headers=co_a.auth,
        json={
            "scope_module": "all",
            "subject_ref": "*",
            "data_class": "vendor_pii",
            "dry_run": False,
        },
    )
    assert bad_assess.status_code == 422

    r_assess = api.client.post(
        "/api/v1/privacy/deletion-assessments",
        headers=co_a.auth,
        json={
            "scope_module": "all",
            "subject_ref": f"vendor:{uuid.uuid4()}",
            "retention_rule_id": rule_id,
            "idempotency_key": "api-idem-1",
        },
    )
    assert r_assess.status_code == 201, r_assess.text
    assess_id = r_assess.json()["id"]
    assert r_assess.json()["status"] == "awaiting_owner_consumer"
    assert r_assess.json()["dry_run"] is True

    # 7. Legal hold: place -> release.
    r_hold = api.client.post(
        "/api/v1/privacy/legal-holds",
        headers=co_a.auth,
        json={
            "hold_code": "LH-API-1",
            "scope_module": "vendors",
            "reason_code": "LITIGATION",
            "reason": "Litigation hold",
        },
    )
    assert r_hold.status_code == 201, r_hold.text
    hold_id = r_hold.json()["id"]
    assert (
        api.client.post(
            f"/api/v1/privacy/legal-holds/{hold_id}/release",
            headers=co_a.auth,
            json={"release_reason": "Settled"},
        ).json()["status"]
        == "released"
    )

    # 8. Controls & multipart evidence upload + clean scan + verify.
    r_ctrl = api.client.post(
        "/api/v1/privacy/controls",
        headers=co_a.auth,
        json={
            "control_code": "CTRL-API-1",
            "framework": "GDPR",
            "title": "Access Control",
            "description": "RBAC policy",
        },
    )
    assert r_ctrl.status_code == 201, r_ctrl.text
    ctrl_id = r_ctrl.json()["id"]

    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"
    r_up = api.client.post(
        f"/api/v1/privacy/controls/{ctrl_id}/evidence",
        headers=co_a.auth,
        data={"title": "RBAC Policy PDF", "evidence_type": "uploaded_file"},
        files={"file": ("rbac.pdf", pdf_bytes, "application/pdf")},
    )
    assert r_up.status_code == 201, r_up.text
    ev_id = r_up.json()["id"]
    assert r_up.json()["scan_status"] == "clean"

    r_ver = api.client.post(
        f"/api/v1/privacy/evidence/{ev_id}/verify",
        headers=co_a.auth,
        json={"verification_notes": "Verified clean PDF"},
    )
    assert r_ver.status_code == 200, r_ver.text
    assert r_ver.json()["status"] == "verified"

    # 9. DSAR lifecycle via HTTP (tenant_admin creates & verifies, uploads DSAR evidence, completes, closes).
    r_dsar = api.client.post(
        "/api/v1/privacy/requests",
        headers=admin_a.auth,
        json={
            "request_number": "DSAR-API-1",
            "kind": "access",
            "subject_ref": "subject:api-user-1",
        },
    )
    assert r_dsar.status_code == 201, r_dsar.text
    dsar_id = r_dsar.json()["id"]

    assert (
        api.client.post(
            f"/api/v1/privacy/requests/{dsar_id}/verify-identity",
            headers=admin_a.auth,
            json={"verification_method": "gov_id"},
        ).json()["status"]
        == "identity_verified"
    )
    assert (
        api.client.post(f"/api/v1/privacy/requests/{dsar_id}/start", headers=admin_a.auth).json()[
            "status"
        ]
        == "in_progress"
    )

    r_dsar_ev = api.client.post(
        f"/api/v1/privacy/requests/{dsar_id}/evidence",
        headers=admin_a.auth,
        json={"title": "Manual Export", "evidence_type": "system_attestation"},
    )
    assert r_dsar_ev.status_code == 201, r_dsar_ev.text
    dsar_ev_id = r_dsar_ev.json()["id"]

    r_comp = api.client.post(
        f"/api/v1/privacy/requests/{dsar_id}/complete",
        headers=admin_a.auth,
        json={
            "outcome": "fulfilled",
            "fulfilment_evidence_ref": f"evidence:{dsar_ev_id}",
            "fulfilment_scope_json": {
                "mode": "manual_documented",
                "modules_covered": ["forms"],
                "actions_recorded": [
                    {
                        "module": "forms",
                        "action_taken": "exported",
                        "record_count": 1,
                        "manual_ticket_ref": "T-1",
                    }
                ],
                "hold_checked": True,
                "blocking_hold_ids": [],
            },
        },
    )
    assert r_comp.status_code == 200, r_comp.text
    assert r_comp.json()["status"] == "fulfilled"

    r_close = api.client.post(f"/api/v1/privacy/requests/{dsar_id}/close", headers=admin_a.auth)
    assert r_close.status_code == 200, r_close.text
    assert r_close.json()["closed_outcome"] == "fulfilled"

    # Retire retention rule (anchor effective_from strictly in the past to avoid container clock skew).
    with databases.owner.begin() as c:
        c.execute(
            text(
                "UPDATE retention_rule SET effective_from = clock_timestamp() - interval '5 seconds' "
                "WHERE id = :rid"
            ),
            {"rid": uuid.UUID(rule_id)},
        )
    assert (
        api.client.post(
            f"/api/v1/privacy/retention-rules/{rule_id}/retire", headers=co_a.auth
        ).json()["status"]
        == "retired"
    )

    # 10. Cross-tenant isolation: Tenant B gets 404 on Tenant A resources and empty lists.
    assert (
        api.client.get(f"/api/v1/privacy/requests/{dsar_id}", headers=co_b.auth).status_code == 404
    )
    assert (
        api.client.get(f"/api/v1/privacy/controls/{ctrl_id}", headers=co_b.auth).status_code == 404
    )
    assert api.client.get("/api/v1/privacy/requests", headers=co_b.auth).json()["items"] == []

    # 11. Remaining GET-by-id, list, and PATCH endpoints.
    assert (
        api.client.get(
            f"/api/v1/privacy/processing-records/{ropa_id}", headers=auditor_a.auth
        ).json()["id"]
        == ropa_id
    )
    assert (
        api.client.get(f"/api/v1/privacy/retention-rules/{rule_id}", headers=auditor_a.auth).json()[
            "id"
        ]
        == rule_id
    )
    assert (
        len(
            api.client.get("/api/v1/privacy/retention-rules", headers=auditor_a.auth).json()[
                "items"
            ]
        )
        >= 1
    )
    assert (
        api.client.get(f"/api/v1/privacy/legal-holds/{hold_id}", headers=auditor_a.auth).json()[
            "id"
        ]
        == hold_id
    )
    assert (
        len(api.client.get("/api/v1/privacy/legal-holds", headers=auditor_a.auth).json()["items"])
        >= 1
    )
    assert (
        api.client.get(
            f"/api/v1/privacy/deletion-assessments/{assess_id}", headers=auditor_a.auth
        ).json()["id"]
        == assess_id
    )
    assert (
        len(
            api.client.get("/api/v1/privacy/deletion-assessments", headers=auditor_a.auth).json()[
                "items"
            ]
        )
        >= 1
    )
    r_ctrl_patch = api.client.patch(
        f"/api/v1/privacy/controls/{ctrl_id}",
        headers=co_a.auth,
        json={"status": "implemented"},
    )
    assert r_ctrl_patch.status_code == 200, r_ctrl_patch.text
    assert r_ctrl_patch.json()["status"] == "implemented"
    assert (
        len(
            api.client.get(
                f"/api/v1/privacy/controls/{ctrl_id}/evidence", headers=auditor_a.auth
            ).json()["items"]
        )
        == 1
    )
    assert (
        api.client.get(f"/api/v1/privacy/evidence/{ev_id}", headers=auditor_a.auth).json()["id"]
        == ev_id
    )
    assert (
        len(
            api.client.get(
                f"/api/v1/privacy/requests/{dsar_id}/evidence", headers=auditor_a.auth
            ).json()["items"]
        )
        == 1
    )

    # DSAR reject endpoint on a second request.
    r_dsar2 = api.client.post(
        "/api/v1/privacy/requests",
        headers=admin_a.auth,
        json={
            "request_number": "DSAR-API-2",
            "kind": "erasure",
            "subject_ref": "subject:api-user-2",
        },
    )
    assert r_dsar2.status_code == 201, r_dsar2.text
    dsar2_id = r_dsar2.json()["id"]
    r_rej = api.client.post(
        f"/api/v1/privacy/requests/{dsar2_id}/reject",
        headers=admin_a.auth,
        json={
            "reason_code": "IDENTITY_UNVERIFIED",
            "outcome_reason": "Identity not verified",
        },
    )
    assert r_rej.status_code == 200, r_rej.text
    assert r_rej.json()["status"] == "rejected"

    # 12. Invalid JSON evidence payloads -> 422 (never 500).
    for bad_json in (
        {"evidence_type": "system_attestation"},
        {
            "title": "Extra",
            "evidence_type": "system_attestation",
            "unexpected": "field",
        },
        {"title": 12345, "evidence_type": "system_attestation"},
        ["not", "an", "object"],
    ):
        r_bad_ev = api.client.post(
            f"/api/v1/privacy/controls/{ctrl_id}/evidence",
            headers=co_a.auth,
            json=bad_json,
        )
        assert r_bad_ev.status_code == 422, r_bad_ev.text
        assert r_bad_ev.headers["content-type"].startswith("application/problem+json")

    # 13. Per-endpoint 403 permission denials.
    assert (
        api.client.post(
            f"/api/v1/privacy/retention-rules/{rule_id}/activate", headers=admin_a.auth
        ).status_code
        == 403
    )
    assert (
        api.client.post(
            f"/api/v1/privacy/retention-rules/{rule_id}/retire", headers=admin_a.auth
        ).status_code
        == 403
    )
    assert (
        api.client.post(
            f"/api/v1/privacy/legal-holds/{hold_id}/release",
            headers=admin_a.auth,
            json={"release_reason": "Denied"},
        ).status_code
        == 403
    )
    assert (
        api.client.post(
            f"/api/v1/privacy/evidence/{ev_id}/verify",
            headers=admin_a.auth,
            json={"verification_notes": "Denied"},
        ).status_code
        == 403
    )
    assert (
        api.client.post(
            f"/api/v1/privacy/controls/{ctrl_id}/evidence",
            headers=admin_a.auth,
            json={"title": "Denied", "evidence_type": "system_attestation"},
        ).status_code
        == 403
    )
    assert (
        api.client.post(
            "/api/v1/privacy/processing-records",
            headers=admin_a.auth,
            json={
                "record_key": "DENIED",
                "name": "Denied",
                "purpose": "Denied",
                "lawful_basis": "contract",
                "data_categories": ["a"],
                "data_subjects": ["b"],
                "data_classification": "internal",
                "owner_department": "IT",
            },
        ).status_code
        == 403
    )
    assert (
        api.client.post(
            "/api/v1/privacy/deletion-assessments",
            headers=admin_a.auth,
            json={"scope_module": "all", "subject_ref": "*"},
        ).status_code
        == 403
    )
    assert (
        api.client.post(
            f"/api/v1/privacy/requests/{dsar2_id}/close", headers=auditor_a.auth
        ).status_code
        == 403
    )
    assert (
        api.client.post(
            f"/api/v1/privacy/requests/{dsar2_id}/reject",
            headers=auditor_a.auth,
            json={"reason_code": "x", "outcome_reason": "y"},
        ).status_code
        == 403
    )

    # 14. Oversized evidence uploads -> 413 (streaming helper limit + middleware Content-Length limit).
    # 10 MiB + 1 byte passes middleware (10 MiB + 64 KiB) and hits _parse_evidence_submission read(limit + 1).
    r_stream_413 = api.client.post(
        f"/api/v1/privacy/controls/{ctrl_id}/evidence",
        headers=co_a.auth,
        data={"title": "Too Big Stream", "evidence_type": "uploaded_file"},
        files={"file": ("big.pdf", b"%PDF-" + b"a" * 10_485_756, "application/pdf")},
    )
    assert r_stream_413.status_code == 413, r_stream_413.text

    # Exceeding middleware max_upload_bytes + 65_536 hits guard_and_headers directly.
    r_mw_413 = api.client.post(
        f"/api/v1/privacy/controls/{ctrl_id}/evidence",
        headers=co_a.auth,
        data={"title": "Too Big Middleware", "evidence_type": "uploaded_file"},
        files={
            "file": (
                "huge.pdf",
                b"%PDF-" + b"a" * (10_485_760 + 70_000),
                "application/pdf",
            )
        },
    )
    assert r_mw_413.status_code == 413, r_mw_413.text

    # 15. Invalid lifecycle transitions -> 409 Conflict.
    assert (
        api.client.post(
            f"/api/v1/privacy/legal-holds/{hold_id}/release",
            headers=co_a.auth,
            json={"release_reason": "Already released"},
        ).status_code
        == 409
    )
    assert (
        api.client.post(
            f"/api/v1/privacy/requests/{dsar_id}/close", headers=admin_a.auth
        ).status_code
        == 409
    )

    # 16. Pagination bounds -> 422.
    assert (
        api.client.get("/api/v1/privacy/controls?limit=0", headers=auditor_a.auth).status_code
        == 422
    )
    assert (
        api.client.get("/api/v1/privacy/controls?limit=201", headers=auditor_a.auth).status_code
        == 422
    )


def test_compliance_report_frameworks_requires_authentication_and_privacy_read(
    api, databases
) -> None:  # type: ignore[no-untyped-def]
    url = "/api/v1/privacy/compliance-reports/frameworks"
    admin = api.signup("Frameworks Auth Org")
    assert api.client.get(url).status_code == 401

    employee = api.invite_and_accept(admin, ["employee"])
    assert api.client.get(url, headers=employee.auth).status_code == 403

    officer = api.invite_and_accept(admin, ["auditor"])
    _grant_compliance_officer(databases, officer)
    ok = api.client.get(url, headers=officer.auth)
    assert ok.status_code == 200, ok.text
    assert {f["id"] for f in ok.json()["frameworks"]} == {"soc2", "iso27001"}
