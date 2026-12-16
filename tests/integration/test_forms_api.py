"""Step 16.7 integration tests: Forms HTTP API, authz, multipart upload, RFC 9457, OpenAPI, RLS."""

from __future__ import annotations

import uuid

import pytest
from trust.modules.forms import attachments as forms_attachments
from trust.shared.files import EICAR, ScanVerdict

from tests.integration.conftest import PASSWORD, Account, Api

pytestmark = pytest.mark.integration

SCHEMA_V1 = {
    "sections": [
        {
            "key": "company",
            "title": "Company",
            "fields": [
                {"key": "legal_name", "label": "Legal Name", "type": "text", "required": True},
                {"key": "soc2_pdf", "label": "SOC2", "type": "file", "required": True},
            ],
        }
    ]
}

VALID_PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"


def test_forms_http_lifecycle_uploads_openapi_and_rfc9457(api: Api) -> None:
    # Unauthenticated request fails closed with RFC 9457 problem+json.
    unauth = api.client.get("/api/v1/forms")
    assert unauth.status_code == 401
    assert unauth.headers["content-type"].startswith("application/problem+json")

    # OpenAPI includes Forms endpoints.
    openapi = api.client.get("/openapi.json")
    assert openapi.status_code == 200
    paths = openapi.json()["paths"]
    assert "/api/v1/forms" in paths
    assert "/api/v1/forms/{form_id}/publish" in paths
    assert "/api/v1/form-submissions/{submission_id}/review" in paths
    assert "/api/v1/form-submissions/{submission_id}/attachments" in paths
    assert "/api/v1/form-attachments/{attachment_id}/download" in paths

    admin = api.signup("Forms Org A")
    employee = api.invite_and_accept(admin, ["employee"])

    # Create template & clone, then update & publish.
    tmpl = api.client.post(
        "/api/v1/forms",
        headers=admin.auth,
        json={
            "key": "kyc_tmpl",
            "title": "KYC Template",
            "is_template": True,
            "schema": SCHEMA_V1,
        },
    )
    assert tmpl.status_code == 201, tmpl.text
    tmpl_id = tmpl.json()["id"]

    cloned = api.client.post(
        f"/api/v1/forms/{tmpl_id}/clone",
        headers=admin.auth,
        json={"key": "kyc_live", "title": "KYC Live", "audience": "both"},
    )
    assert cloned.status_code == 201, cloned.text
    fid = cloned.json()["id"]

    patched = api.client.patch(
        f"/api/v1/forms/{fid}",
        headers=admin.auth,
        json={"title": "KYC Live v1"},
    )
    assert patched.status_code == 200 and patched.json()["title"] == "KYC Live v1"

    draft_upd = api.client.put(
        f"/api/v1/forms/{fid}/draft",
        headers=admin.auth,
        json={"schema": SCHEMA_V1},
    )
    assert draft_upd.status_code == 200

    pub = api.client.post(f"/api/v1/forms/{fid}/publish", headers=admin.auth)
    assert pub.status_code == 200 and pub.json()["status"] == "published"

    # Employee creates submission & uploads clean + malicious attachments.
    sub_r = api.client.post(
        f"/api/v1/forms/{fid}/submissions",
        headers=employee.auth,
        json={"answers": {"legal_name": "Acme Corp"}},
    )
    assert sub_r.status_code == 201, sub_r.text
    sid = sub_r.json()["id"]

    clean_att = api.client.post(
        f"/api/v1/form-submissions/{sid}/attachments",
        headers=employee.auth,
        data={"field_key": "soc2_pdf"},
        files={"file": ("soc2.pdf", VALID_PDF, "application/pdf")},
    )
    assert clean_att.status_code == 201, clean_att.text
    att_body = clean_att.json()
    assert att_body["status"] == "released"
    assert "storage_key" not in att_body
    att_id = att_body["id"]

    bad_att = api.client.post(
        f"/api/v1/form-submissions/{sid}/attachments",
        headers=employee.auth,
        data={"field_key": "soc2_pdf"},
        files={"file": ("eicar.txt", EICAR, "text/plain")},
    )
    assert bad_att.status_code == 201
    assert bad_att.json()["status"] == "rejected"
    bad_id = bad_att.json()["id"]

    # Rejected attachment cannot be downloaded (409 problem+json); released downloads cleanly.
    bad_dl = api.client.get(f"/api/v1/form-attachments/{bad_id}/download", headers=employee.auth)
    assert bad_dl.status_code == 409
    assert bad_dl.headers["content-type"].startswith("application/problem+json")

    good_dl = api.client.get(f"/api/v1/form-attachments/{att_id}/download", headers=employee.auth)
    assert good_dl.status_code == 200
    assert good_dl.content == VALID_PDF
    assert good_dl.headers["x-content-type-options"] == "nosniff"
    assert "attachment;" in good_dl.headers["content-disposition"]

    att_list = api.client.get(f"/api/v1/form-submissions/{sid}/attachments", headers=employee.auth)
    assert att_list.status_code == 200 and len(att_list.json()["items"]) == 2

    # GET /forms/{id} and GET /form-attachments/{id} happy paths (no storage_key leaked).
    got_form = api.client.get(f"/api/v1/forms/{fid}", headers=employee.auth)
    assert got_form.status_code == 200 and got_form.json()["id"] == fid
    got_att = api.client.get(f"/api/v1/form-attachments/{att_id}", headers=employee.auth)
    assert got_att.status_code == 200 and got_att.json()["id"] == att_id
    assert "storage_key" not in got_att.json()

    # retry-scan returns 409 for released/rejected attachments.
    for non_q_id in (att_id, bad_id):
        retry_409 = api.client.post(
            f"/api/v1/form-attachments/{non_q_id}/retry-scan", headers=admin.auth
        )
        assert retry_409.status_code == 409
        assert retry_409.headers["content-type"].startswith("application/problem+json")

    # Submit, return for changes, edit, resubmit, accept.
    submitted = api.client.post(f"/api/v1/form-submissions/{sid}/submit", headers=employee.auth)
    assert submitted.status_code == 200 and submitted.json()["status"] == "submitted"

    bad_rev = api.client.post(
        f"/api/v1/form-submissions/{sid}/review",
        headers=admin.auth,
        json={"decision": "returned_for_changes", "reason": ""},
    )
    assert bad_rev.status_code == 422
    assert bad_rev.headers["content-type"].startswith("application/problem+json")

    ret = api.client.post(
        f"/api/v1/form-submissions/{sid}/review",
        headers=admin.auth,
        json={"decision": "returned_for_changes", "reason": "Clarify name"},
    )
    assert ret.status_code == 200 and ret.json()["status"] == "returned_for_changes"

    edit_r = api.client.put(
        f"/api/v1/form-submissions/{sid}/draft",
        headers=employee.auth,
        json={"answers": {"legal_name": "Acme Corporation"}},
    )
    assert edit_r.status_code == 200

    resub = api.client.post(f"/api/v1/form-submissions/{sid}/submit", headers=employee.auth)
    assert resub.status_code == 200 and resub.json()["status"] == "submitted"

    acc = api.client.post(
        f"/api/v1/form-submissions/{sid}/review",
        headers=admin.auth,
        json={"decision": "accepted"},
    )
    assert acc.status_code == 200 and acc.json()["status"] == "accepted"

    detail = api.client.get(f"/api/v1/form-submissions/{sid}", headers=admin.auth)
    assert detail.status_code == 200 and len(detail.json()["history"]) == 5

    # Version creation & archiving.
    v2 = api.client.post(
        f"/api/v1/forms/{fid}/versions", headers=admin.auth, json={"schema": SCHEMA_V1}
    )
    assert v2.status_code == 201 and v2.json()["version_no"] == 2
    arch = api.client.post(f"/api/v1/forms/{fid}/archive", headers=admin.auth)
    assert arch.status_code == 200 and arch.json()["status"] == "archived"


def test_forms_api_authz_upload_limit_and_cross_tenant_isolation(api: Api) -> None:
    admin_a = api.signup("Forms Isolation A")
    emp_a = api.invite_and_accept(admin_a, ["employee"])
    auditor_a = api.invite_and_accept(admin_a, ["auditor"])
    admin_b = api.signup("Forms Isolation B")

    # Onboard an external vendor user in Tenant A using existing vendor/invite APIs.
    v_email = f"ext-{uuid.uuid4().hex[:8]}@vendor.example"
    vr = api.client.post(
        "/api/v1/vendors",
        headers=admin_a.auth,
        json={
            "legal_name": "Ext Vendor Co",
            "category": "IT Services",
            "country": "in",
            "contact_name": "Vera",
            "contact_email": v_email,
        },
    )
    assert vr.status_code == 201, vr.text
    vid = vr.json()["id"]
    assert api.client.post(f"/api/v1/vendors/{vid}/invite", headers=admin_a.auth).status_code == 200
    vc = api.new_client()
    vacc = vc.post(
        "/api/v1/invitations/accept",
        json={"token": api.last_link_token(v_email), "display_name": "Vera", "password": PASSWORD},
    )
    assert vacc.status_code == 200, vacc.text
    vtok = vacc.json()["access_token"]
    vme = vc.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {vtok}"}).json()
    ext_vendor = Account(v_email, PASSWORD, vtok, vacc.json()["tenant_id"], vme["user"]["id"])

    # Employee without form.build cannot create forms.
    forbidden = api.client.post(
        "/api/v1/forms",
        headers=emp_a.auth,
        json={"key": "nope", "title": "Nope", "schema": SCHEMA_V1},
    )
    assert forbidden.status_code == 403
    assert forbidden.headers["content-type"].startswith("application/problem+json")

    form = api.client.post(
        "/api/v1/forms",
        headers=admin_a.auth,
        json={"key": "iso_form", "title": "Iso Form", "schema": SCHEMA_V1},
    )
    assert form.status_code == 201
    fid = form.json()["id"]
    api.client.post(f"/api/v1/forms/{fid}/publish", headers=admin_a.auth)

    sub = api.client.post(
        f"/api/v1/forms/{fid}/submissions",
        headers=emp_a.auth,
        json={"answers": {"legal_name": "Org A"}},
    )
    sid = sub.json()["id"]

    # Employee and auditor cannot review submissions; auditor cannot retry-scan.
    rev_forbidden = api.client.post(
        f"/api/v1/form-submissions/{sid}/review",
        headers=emp_a.auth,
        json={"decision": "accepted"},
    )
    assert rev_forbidden.status_code == 403

    att = api.client.post(
        f"/api/v1/form-submissions/{sid}/attachments",
        headers=emp_a.auth,
        data={"field_key": "soc2_pdf"},
        files={"file": ("ok.pdf", VALID_PDF, "application/pdf")},
    )
    att_id = att.json()["id"]

    retry_forbidden = api.client.post(
        f"/api/v1/form-attachments/{att_id}/retry-scan", headers=auditor_a.auth
    )
    assert retry_forbidden.status_code == 403
    assert retry_forbidden.headers["content-type"].startswith("application/problem+json")

    # External vendor cannot see internal-only form (404) or employee's submission (404)
    # or access internal operational quarantine listings (403).
    assert api.client.get("/api/v1/forms", headers=ext_vendor.auth).json()["items"] == []
    assert api.client.get(f"/api/v1/forms/{fid}", headers=ext_vendor.auth).status_code == 404
    assert (
        api.client.get(f"/api/v1/form-submissions/{sid}", headers=ext_vendor.auth).status_code
        == 404
    )
    assert (
        api.client.get("/api/v1/form-attachments/quarantined", headers=ext_vendor.auth).status_code
        == 403
    )

    # Oversized upload via middleware Content-Length (413) AND endpoint read(limit + 1) (413 PAYLOAD_TOO_LARGE).
    oversized = api.client.post(
        f"/api/v1/form-submissions/{sid}/attachments",
        headers={**emp_a.auth, "Content-Length": str(50 * 1024 * 1024)},
        data={"field_key": "soc2_pdf"},
        files={"file": ("big.pdf", VALID_PDF, "application/pdf")},
    )
    assert oversized.status_code == 413
    assert oversized.headers["content-type"].startswith("application/problem+json")

    limit = api.client.app.state.ctx.settings.max_upload_bytes  # type: ignore[union-attr]
    endpoint_over = b"%PDF-1.4\n" + b"a" * (limit - 8)
    assert len(endpoint_over) == limit + 1
    ep_oversized = api.client.post(
        f"/api/v1/form-submissions/{sid}/attachments",
        headers=emp_a.auth,
        data={"field_key": "soc2_pdf"},
        files={"file": ("limit_plus_one.pdf", endpoint_over, "application/pdf")},
    )
    assert ep_oversized.status_code == 413
    assert ep_oversized.json()["code"] == "PAYLOAD_TOO_LARGE"

    # Cross-tenant isolation: Tenant B cannot list or fetch Tenant A's forms, submissions, or attachments.
    assert api.client.get("/api/v1/forms", headers=admin_b.auth).json()["items"] == []
    assert api.client.get("/api/v1/form-submissions", headers=admin_b.auth).json()["items"] == []
    for path in (
        f"/api/v1/forms/{fid}",
        f"/api/v1/form-submissions/{sid}",
        f"/api/v1/form-attachments/{att_id}",
        f"/api/v1/form-attachments/{att_id}/download",
    ):
        r = api.client.get(path, headers=admin_b.auth)
        assert r.status_code == 404, f"expected 404 on {path}, got {r.status_code}"
        assert r.headers["content-type"].startswith("application/problem+json")


def test_forms_api_description_length_boundary(api: Api) -> None:
    admin = api.signup("Forms Desc Org")

    # 1,000 characters is accepted on create and update; 1,001 returns 422 (not 500).
    ok_desc = "d" * 1000
    too_long_desc = "d" * 1001

    bad_create = api.client.post(
        "/api/v1/forms",
        headers=admin.auth,
        json={
            "key": "desc_too_long",
            "title": "Desc Too Long",
            "description": too_long_desc,
            "schema": SCHEMA_V1,
        },
    )
    assert bad_create.status_code == 422

    ok_create = api.client.post(
        "/api/v1/forms",
        headers=admin.auth,
        json={
            "key": "desc_exact_1000",
            "title": "Desc Exact 1000",
            "description": ok_desc,
            "schema": SCHEMA_V1,
        },
    )
    assert ok_create.status_code == 201, ok_create.text
    fid = ok_create.json()["id"]

    bad_patch = api.client.patch(
        f"/api/v1/forms/{fid}",
        headers=admin.auth,
        json={"description": too_long_desc},
    )
    assert bad_patch.status_code == 422

    ok_patch = api.client.patch(
        f"/api/v1/forms/{fid}",
        headers=admin.auth,
        json={"description": ok_desc},
    )
    assert ok_patch.status_code == 200
    assert len(ok_patch.json()["description"]) == 1000


def test_forms_api_pagination_boundaries_and_isolation(api: Api) -> None:
    admin_a = api.signup("Forms Page Org A")
    admin_b = api.signup("Forms Page Org B")

    # Create and publish 5 forms in Tenant A.
    form_ids: list[str] = []
    for idx in range(5):
        cr = api.client.post(
            "/api/v1/forms",
            headers=admin_a.auth,
            json={
                "key": f"page_form_{idx}",
                "title": f"Page Form {idx}",
                "schema": SCHEMA_V1,
            },
        )
        assert cr.status_code == 201, cr.text
        fid = cr.json()["id"]
        assert (
            api.client.post(f"/api/v1/forms/{fid}/publish", headers=admin_a.auth).status_code == 200
        )
        form_ids.append(fid)

    # Create 5 submissions on the first form and 5 attachments on the first submission.
    sub_ids: list[str] = []
    for idx in range(5):
        sr = api.client.post(
            f"/api/v1/forms/{form_ids[0]}/submissions",
            headers=admin_a.auth,
            json={"answers": {"legal_name": f"Vendor {idx}"}},
        )
        assert sr.status_code == 201, sr.text
        sub_ids.append(sr.json()["id"])

    att_ids: list[str] = []
    for idx in range(5):
        ar = api.client.post(
            f"/api/v1/form-submissions/{sub_ids[0]}/attachments",
            headers=admin_a.auth,
            data={"field_key": "soc2_pdf"},
            files={"file": (f"doc_{idx}.pdf", VALID_PDF, "application/pdf")},
        )
        assert ar.status_code == 201, ar.text
        att_ids.append(ar.json()["id"])

    # Helper to verify multi-page deterministic traversal and boundary validation.
    for path, expected_ids in (
        ("/api/v1/forms", set(form_ids)),
        ("/api/v1/form-submissions", set(sub_ids)),
        (f"/api/v1/form-submissions/{sub_ids[0]}/attachments", set(att_ids)),
    ):
        p1 = api.client.get(f"{path}?limit=2&offset=0", headers=admin_a.auth)
        p2 = api.client.get(f"{path}?limit=2&offset=2", headers=admin_a.auth)
        p3 = api.client.get(f"{path}?limit=2&offset=4", headers=admin_a.auth)
        assert p1.status_code == 200 and len(p1.json()["items"]) == 2
        assert p2.status_code == 200 and len(p2.json()["items"]) == 2
        assert p3.status_code == 200 and len(p3.json()["items"]) == 1

        collected = [
            item["id"]
            for page in (p1.json()["items"], p2.json()["items"], p3.json()["items"])
            for item in page
        ]
        assert len(collected) == 5
        assert set(collected) == expected_ids

        # Boundary & empty page checks.
        assert api.client.get(f"{path}?limit=1&offset=0", headers=admin_a.auth).status_code == 200
        assert api.client.get(f"{path}?limit=200&offset=0", headers=admin_a.auth).status_code == 200
        empty = api.client.get(f"{path}?limit=100&offset=100", headers=admin_a.auth)
        assert empty.status_code == 200 and empty.json() == {"items": []}

        # Invalid limit/offset values return 422.
        for bad_qs in ("limit=0", "limit=201", "offset=-1"):
            bad = api.client.get(f"{path}?{bad_qs}", headers=admin_a.auth)
            assert bad.status_code == 422, (
                f"expected 422 for {path}?{bad_qs}, got {bad.status_code}"
            )

    # Tenant B sees empty pages for Tenant A's resources.
    assert api.client.get("/api/v1/forms?limit=100&offset=0", headers=admin_b.auth).json() == {
        "items": []
    }
    assert api.client.get(
        "/api/v1/form-submissions?limit=100&offset=0", headers=admin_b.auth
    ).json() == {"items": []}
    assert (
        api.client.get(
            f"/api/v1/form-submissions/{sub_ids[0]}/attachments?limit=100&offset=0",
            headers=admin_b.auth,
        ).status_code
        == 404
    )


def test_forms_api_quarantined_operational_endpoint(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = api.signup("Forms Q Ops Org")
    emp = api.invite_and_accept(admin, ["employee"])

    assert (
        api.client.get("/api/v1/form-attachments/quarantined", headers=admin.auth).status_code
        == 200
    )
    assert (
        api.client.get("/api/v1/form-attachments/quarantined", headers=emp.auth).status_code == 403
    )
    assert (
        api.client.get(
            "/api/v1/form-attachments/quarantined?limit=101", headers=admin.auth
        ).status_code
        == 422
    )
    assert (
        api.client.get(
            "/api/v1/form-attachments/quarantined?older_than_minutes=0", headers=admin.auth
        ).status_code
        == 422
    )

    # Verify HTTP 409 retry-limit rejection persists form.attachment.retry_limit_exceeded in audit_event.
    class _TimeoutScanner:
        def scan(self, data: bytes, content_type: str) -> ScanVerdict:
            raise TimeoutError("scanner timeout")

    monkeypatch.setattr(forms_attachments, "SCANNER", _TimeoutScanner())
    cr = api.client.post(
        "/api/v1/forms",
        headers=admin.auth,
        json={"key": "q_http_retry", "title": "Q HTTP Retry", "schema": SCHEMA_V1},
    )
    assert cr.status_code == 201
    fid = cr.json()["id"]
    assert api.client.post(f"/api/v1/forms/{fid}/publish", headers=admin.auth).status_code == 200
    sr = api.client.post(
        f"/api/v1/forms/{fid}/submissions",
        headers=admin.auth,
        json={"answers": {"legal_name": "Retry Co"}},
    )
    assert sr.status_code == 201
    sid = sr.json()["id"]
    up = api.client.post(
        f"/api/v1/form-submissions/{sid}/attachments",
        headers=admin.auth,
        data={"field_key": "soc2_pdf"},
        files={"file": ("stuck.pdf", VALID_PDF, "application/pdf")},
    )
    assert up.status_code == 201 and up.json()["status"] == "quarantined"
    att_id = up.json()["id"]

    for _ in range(5):
        rr = api.client.post(f"/api/v1/form-attachments/{att_id}/retry-scan", headers=admin.auth)
        assert rr.status_code == 200 and rr.json()["status"] == "quarantined"

    r6 = api.client.post(f"/api/v1/form-attachments/{att_id}/retry-scan", headers=admin.auth)
    assert r6.status_code == 409

    audits = api.client.get(
        "/api/v1/audit-events?action=form.attachment.retry_limit_exceeded",
        headers=admin.auth,
    )
    assert audits.status_code == 200
    matched = [e for e in audits.json()["items"] if e["resource_id"] == att_id]
    assert len(matched) == 1
