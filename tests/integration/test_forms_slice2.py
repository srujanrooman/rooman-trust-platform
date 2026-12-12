"""Integration tests for Forms Slice 2: Kanban, analytics/reports, Vault field encryption, retention/legal-hold, SSRF guard, and AI/PDF form generation."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from tests.integration.conftest import Api

from trust.modules.forms.models import FormSubmission
from trust.shared.db import tenant_session

pytestmark = pytest.mark.integration


def test_forms_slice2_vault_encryption_kanban_analytics_retention_and_ai(
    api: Api, databases
) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup("Forms Slice2 Org")
    reviewer = api.invite_and_accept(admin, ["procurement_manager"])
    other = api.signup("Other Tenant Org")

    # 1. Vault-backed sensitive field encryption + public view tracking
    f_resp = api.client.post(
        "/api/v1/forms",
        headers=admin.auth,
        json={
            "key": "kyc-form",
            "title": "KYC Intake",
            "audience": "both",
            "schema": {
                "sections": [
                    {
                        "key": "s1",
                        "title": "Identity",
                        "fields": [
                            {
                                "key": "tax_id",
                                "label": "Tax ID",
                                "type": "text",
                                "required": True,
                                "sensitive": True,
                            },
                            {
                                "key": "company",
                                "label": "Company",
                                "type": "text",
                                "required": True,
                            },
                        ],
                    }
                ]
            },
        },
    )
    assert f_resp.status_code == 201, f_resp.text
    form_id = f_resp.json()["id"]
    assert (
        api.client.post(f"/api/v1/forms/{form_id}/publish", headers=admin.auth).status_code == 200
    )

    # SSRF protection on webhooks
    ssrf = api.client.post(
        f"/api/v1/forms/{form_id}/webhooks",
        headers=admin.auth,
        json={"url": "http://169.254.169.254/latest/meta-data/"},
    )
    assert ssrf.status_code == 422

    # Submit via authenticated user -> verify ciphertext in DB & plaintext on authorized GET
    sub_resp = api.client.post(
        f"/api/v1/forms/{form_id}/submissions",
        headers=admin.auth,
        json={"answers": {"tax_id": "29ABCDE1234F1Z5", "company": "Rooman Pvt"}},
    )
    assert sub_resp.status_code == 201
    sub_id = sub_resp.json()["id"]
    assert (
        api.client.post(f"/api/v1/form-submissions/{sub_id}/submit", headers=admin.auth).status_code
        == 200
    )

    tid = uuid.UUID(admin.tenant_id)
    with tenant_session(tid, api.client.app.state.ctx.engine, None) as s:
        raw_sub = s.get(FormSubmission, uuid.UUID(sub_id))
        assert raw_sub is not None
        assert "tax_id" in raw_sub.encrypted_fields
        assert isinstance(raw_sub.answers["tax_id"], dict)
        assert raw_sub.answers["tax_id"]["__enc__"] is True
        assert "29ABCDE1234F1Z5" not in str(raw_sub.answers["tax_id"])

    detail = api.client.get(f"/api/v1/form-submissions/{sub_id}", headers=admin.auth)
    assert detail.status_code == 200
    assert detail.json()["answers"]["tax_id"] == "29ABCDE1234F1Z5"
    assert (
        api.client.get(f"/api/v1/form-submissions/{sub_id}", headers=other.auth).status_code == 404
    )

    # 2. Kanban transition (four-eyes enforced)
    assert (
        api.client.post(
            f"/api/v1/form-submissions/{sub_id}/kanban",
            headers=admin.auth,
            json={"to_status": "accepted"},
        ).status_code
        == 403
    )
    kb = api.client.post(
        f"/api/v1/form-submissions/{sub_id}/kanban",
        headers=reviewer.auth,
        json={"to_status": "accepted", "reason": "Verified via Kanban"},
    )
    assert kb.status_code == 200 and kb.json()["status"] == "accepted"

    # 3. Analytics & custom/scheduled reports
    an = api.client.get("/api/v1/forms-analytics", headers=admin.auth)
    assert an.status_code == 200
    assert an.json()["total_submissions"] >= 1
    assert an.json()["by_status"]["accepted"] >= 1

    rep = api.client.post(
        "/api/v1/form-reports",
        headers=admin.auth,
        json={"name": "Monthly KYC", "report_type": "summary", "recipients": ["ops@rooman.net"]},
    )
    assert rep.status_code == 201
    rep_id = rep.json()["id"]
    run_rep = api.client.post(
        f"/api/v1/form-reports/{rep_id}/run",
        headers=admin.auth,
        json={"deliver_email": True},
    )
    assert run_rep.status_code == 200
    assert run_rep.json()["delivered_to"] == ["ops@rooman.net"]

    # 4. Retention purge with LegalHold protection
    hold_id = uuid.uuid4()
    with databases.owner.begin() as c:
        c.execute(
            text(
                "INSERT INTO legal_hold (id, tenant_id, hold_code, scope_module, reason_code, reason, status, placed_by, placed_at) "
                "VALUES (:id, :tid, 'LH-FORMS-1', 'forms', 'LITIGATION', 'Active hold', 'active', :uid, now())"
            ),
            {"id": hold_id, "tid": tid, "uid": uuid.UUID(admin.user_id)},
        )

    held_purge = api.client.post(
        "/api/v1/forms/retention/assess-purge",
        headers=admin.auth,
        json={"retention_days": 0, "dry_run": False, "form_id": form_id},
    )
    assert held_purge.status_code == 200, held_purge.text
    assert held_purge.json()["skipped_legal_hold"] >= 1
    assert held_purge.json()["purged"] == 0

    with databases.owner.begin() as c:
        c.execute(
            text(
                "UPDATE legal_hold SET status = 'released', released_at = now(), "
                "released_by = :uid, release_reason = 'Settled' WHERE id = :id"
            ),
            {"id": hold_id, "uid": uuid.UUID(admin.user_id)},
        )

    dry = api.client.post(
        "/api/v1/forms/retention/assess-purge",
        headers=admin.auth,
        json={"retention_days": 0, "dry_run": True, "form_id": form_id},
    )
    assert dry.status_code == 200 and dry.json()["matched"] >= 1 and dry.json()["purged"] == 0

    exec_purge = api.client.post(
        "/api/v1/forms/retention/assess-purge",
        headers=admin.auth,
        json={"retention_days": 0, "dry_run": False, "form_id": form_id},
    )
    assert exec_purge.status_code == 200 and exec_purge.json()["purged"] >= 1
    purged_sub = api.client.get(f"/api/v1/form-submissions/{sub_id}", headers=admin.auth).json()
    assert purged_sub["answers"] == {"_purged": True}

    # 5. AI Form Generation & Document-to-Form extraction (draft only, requires human review)
    ai_gen_resp = api.client.post(
        "/api/v1/forms/ai/generate",
        headers=admin.auth,
        json={"prompt": "Vendor Name\nEmail Address\nPhone Number\nConsent", "create_draft": True},
    )
    assert ai_gen_resp.status_code == 200, ai_gen_resp.text
    assert ai_gen_resp.json()["requires_human_review"] is True
    assert ai_gen_resp.json()["draft_form"]["status"] == "draft"

    doc_resp = api.client.post(
        "/api/v1/forms/ai/extract-document",
        headers=admin.auth,
        data={"create_draft": "true"},
        files={
            "file": (
                "intake.txt",
                b"Company Name: Acme\nContact Email: a@acme.test\n",
                "text/plain",
            )
        },
    )
    assert doc_resp.status_code == 200, doc_resp.text
    assert doc_resp.json()["draft_form"]["status"] == "draft"
    assert doc_resp.json()["extracted_answers"]["company_name"] == "Acme"
