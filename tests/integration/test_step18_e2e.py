"""Step 18.10 cross-module E2E integration tests (Vendors -> Documents -> Contracts -> Forms -> Trust AI)."""

from __future__ import annotations

import json
import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import text
from trust.api.ai_wiring import build_ai_gateway
from trust.modules.documents.access import MultiModuleDocumentAccessPort
from trust.modules.documents.service import extract_and_index_document
from trust.modules.trust_ai.providers import (
    ModelRequest,
    ModelResponse,
    PrivateRuntimeProvider,
    ProviderCapabilities,
    ProviderHealth,
)
from trust.modules.vendors.doc_access import authorize_and_get_vendor_document
from trust.platform.context import build_context
from trust.shared.ai_ports import ActorSnapshot
from trust.shared.db import tenant_session, unscoped_session
from trust.shared.settings import Settings

from tests.integration.conftest import PASSWORD, Account, Api
from tests.integration.test_ai_hardening import _seed_prompt
from tests.integration.test_contracts_ai import (
    _create_contract_with_doc,
    _onboard_active_vendor,
    _seed_contract_prompts,
)
from tests.integration.test_forms_ai import (
    _create_published_form,
    _create_submission_with_attachment,
)
from tests.integration.test_vendors_ai import _seed_vendor_prompts

pytestmark = pytest.mark.integration


class _CrossModulePrivateProvider:
    """Deterministic test provider returning task-appropriate grounded outputs."""

    def __init__(self, doc_ids_by_task: dict[str, str]) -> None:
        self._doc_ids = doc_ids_by_task
        self.calls: list[ModelRequest] = []

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities("mock-private", "private", True, 32_768, True)

    def health(self) -> ProviderHealth:
        return ProviderHealth(True, "ok")

    def generate(self, request: ModelRequest) -> ModelResponse:
        self.calls.append(request)
        doc_id = self._doc_ids.get(request.task_key)
        citations = [{"source_document_id": doc_id, "page_no": 1}] if doc_id else []
        if request.task_key == "vendor_document_extraction":
            payload: dict[str, Any] = {
                "task_key": request.task_key,
                "summary": "Extracted tax registration expiry date.",
                "findings": [
                    {
                        "kind": "expiry_date",
                        "requirement_key": "tax_registration",
                        "expires_on": "2029-11-30",
                        "evidence": "Valid until: 2029-11-30",
                        "source_document_id": doc_id,
                        "page_no": 1,
                    }
                ],
                "citations": citations,
                "confidence": 0.92,
            }
        elif request.task_key == "contract_clause_identification":
            payload = {
                "task_key": request.task_key,
                "summary": "Identified confidentiality clause.",
                "findings": [
                    {
                        "kind": "identified_clause",
                        "clause_type": "confidentiality",
                        "title": "Mutual Confidentiality",
                        "body": "Both parties shall keep proprietary information confidential for 3 years.",
                        "detail": "3-year confidentiality obligation.",
                        "evidence": "Confidentiality: Both parties shall keep proprietary information confidential",
                        "source_document_id": doc_id,
                        "page_no": 1,
                    }
                ],
                "citations": citations,
                "confidence": 0.89,
            }
        elif request.task_key == "form_validation_assistance":
            payload = {
                "task_key": request.task_key,
                "summary": "Validation assistance complete.",
                "findings": [
                    {
                        "kind": "missing_required",
                        "field_key": "contact_email",
                        "severity": "info",
                        "detail": "All required fields and evidence appear present.",
                        "evidence": "ISO 27001 Certificate",
                        "source_document_id": doc_id,
                        "page_no": 1,
                    }
                ],
                "citations": citations,
                "confidence": 0.85,
            }
        elif request.task_key == "contract_summary":
            payload = {
                "task_key": request.task_key,
                "summary": "Contract summary complete.",
                "findings": [
                    {
                        "kind": "key_term",
                        "topic": "Liability",
                        "detail": "Aggregate liability capped at 12 months fees.",
                        "evidence": "Aggregate liability capped at 12 months fees.",
                        "source_document_id": doc_id,
                        "page_no": 1,
                    }
                ],
                "citations": citations,
                "confidence": 0.87,
            }
        else:
            payload = {
                "task_key": request.task_key,
                "summary": "Form response analysis complete.",
                "findings": [
                    {
                        "kind": "completeness_note",
                        "field_key": "encryption_at_rest",
                        "severity": "info",
                        "detail": "Encryption at rest matches attached ISO certificate.",
                        "evidence": "Encryption at rest: AES-256 enabled",
                        "source_document_id": doc_id,
                        "page_no": 1,
                    }
                ],
                "citations": citations,
                "confidence": 0.88,
            }
        return ModelResponse(
            provider_id="mock-private",
            model_id="mock-private-v1",
            model_version="1.0",
            raw_text=json.dumps(payload),
            parsed_json=payload,
            input_tokens=80,
            output_tokens=40,
            latency_ms=5,
            estimated_cost_usd=Decimal(0),
        )


def _ctx(databases: Any, *, env: str = "test") -> Any:
    return build_context(
        Settings(
            app_env=env,
            jwt_secret="test-secret-please-change-0123456789",
            vault_master_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
            ai_allow_cloud_providers=False,
            ai_cloud_zdr_approved=False,
        ),
        databases.app,
    )


def test_step18_cross_module_vendor_contract_forms_ai_e2e(
    api: Api, databases: Any
) -> None:
    """Connected lifecycle across Vendors, Documents, Contracts, Forms, and Trust AI.

    Note: AI job execution is invoked directly via `AIGateway.execute_job()` (live RabbitMQ
    `trust.ai` worker consumer wiring remains deferred).
    """
    _seed_vendor_prompts(databases.owner)
    _seed_contract_prompts(databases.owner)
    _seed_prompt(databases.owner, "form_validation_assistance")
    _seed_prompt(databases.owner, "form_response_analysis")

    admin = api.signup("Step18 E2E Org")
    tid = uuid.UUID(admin.tenant_id)
    ctx = _ctx(databases)

    # 1. Vendor -> Document -> Extraction -> Review/Apply -> Vendor Approval
    vr = api.client.post(
        "/api/v1/vendors",
        headers=admin.auth,
        json={
            "legal_name": "E2E Globex",
            "category": "it",
            "country": "IN",
            "contact_name": "Vera",
            "contact_email": "vera-e2e@globex.example",
        },
    )
    assert vr.status_code == 201, vr.text
    vid = vr.json()["id"]
    assert (
        api.client.post(f"/api/v1/vendors/{vid}/invite", headers=admin.auth).status_code
        == 200
    )
    vc = api.new_client()
    acc = vc.post(
        "/api/v1/invitations/accept",
        json={
            "token": api.last_link_token("vera-e2e@globex.example"),
            "display_name": "Vera",
            "password": PASSWORD,
        },
    )
    assert acc.status_code == 200, acc.text
    v_tok = acc.json()["access_token"]
    v_me = vc.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {v_tok}"}
    ).json()
    vu = Account(
        "vera-e2e@globex.example",
        PASSWORD,
        v_tok,
        acc.json()["tenant_id"],
        v_me["user"]["id"],
    )
    assert (
        api.client.put(
            f"/api/v1/vendors/{vid}",
            headers=vu.auth,
            json={"tax_id": "29ABCDE1234F1Z5"},
        ).status_code
        == 200
    )

    docs = {
        "business_registration": b"Certificate of Incorporation\nLegal name: E2E Globex",
        "tax_registration": b"GSTIN: 29ABCDE1234F1Z5\nValid until: 2029-11-30",
        "bank_proof": b"Bank account 1234567890 IFSC HDFC0001234",
    }
    tax_doc_id = ""
    for doc_type, payload in docs.items():
        up = api.client.post(
            f"/api/v1/vendors/{vid}/documents",
            headers=vu.auth,
            data={"doc_type": doc_type},
            files={"file": (f"{doc_type}.txt", payload, "text/plain")},
        )
        assert up.status_code == 201, up.text
        if doc_type == "tax_registration":
            tax_doc_id = up.json()["id"]

    v_actor = ActorSnapshot(
        uuid.UUID(admin.user_id),
        tid,
        "human",
        "internal",
        None,
        frozenset({"vendor.read"}),
    )
    v_doc_access = MultiModuleDocumentAccessPort(
        {
            "vendors": lambda a, did, exp: authorize_and_get_vendor_document(
                databases.app, a, did, expected_sha256=exp
            )
        }
    )
    extract_and_index_document(
        databases.app,
        api.objects,
        v_doc_access,
        v_actor,
        "vendors",
        uuid.UUID(tax_doc_id),
    )

    # 2. Contract -> Document -> Clause Identification -> Review/Apply
    assert (
        api.client.post(
            f"/api/v1/vendors/{vid}/onboarding/submit", headers=vu.auth, json={}
        ).status_code
        == 200
    )
    assert (
        api.client.post(
            f"/api/v1/vendors/{vid}/onboarding/start-review",
            headers=admin.auth,
            json={},
        ).status_code
        == 200
    )
    for k in docs:
        assert (
            api.client.put(
                f"/api/v1/vendors/{vid}/checklist/{k}",
                headers=admin.auth,
                json={"status": "verified"},
            ).status_code
            == 200
        )
    assert (
        api.client.post(
            f"/api/v1/vendors/{vid}/onboarding/approve",
            headers=admin.auth,
            json={"risk_tier": "low"},
        ).status_code
        == 200
    )

    cid, c_doc_id, _ = _create_contract_with_doc(api, admin, vid, databases)

    # 3. Forms: Submitter's own draft -> form_validation_assistance; Internal submitted -> form_response_analysis
    fid = _create_published_form(api, admin)
    draft_sid, draft_att_id = _create_submission_with_attachment(
        api, admin, fid, databases
    )
    int_sid, int_att_id = _create_submission_with_attachment(api, admin, fid, databases)
    assert (
        api.client.post(
            f"/api/v1/form-submissions/{int_sid}/submit", headers=admin.auth
        ).status_code
        == 200
    )

    gw = build_ai_gateway(databases.app)
    gw._private_provider = _CrossModulePrivateProvider(
        {
            "vendor_document_extraction": tax_doc_id,
            "contract_clause_identification": c_doc_id,
            "form_validation_assistance": draft_att_id,
            "form_response_analysis": int_att_id,
        }
    )

    # Execute Vendor extraction & apply via HTTP review API
    j_vendor = api.client.post(
        "/api/v1/ai/jobs",
        headers={**admin.auth, "Idempotency-Key": "e2e-v-1"},
        json={
            "task_key": "vendor_document_extraction",
            "subject_module": "vendors",
            "subject_id": vid,
            "source_document_ids": [tax_doc_id],
        },
    )
    assert j_vendor.status_code == 202, j_vendor.text
    ex_vendor = gw.execute_job(ctx, tid, uuid.UUID(j_vendor.json()["id"]))
    assert ex_vendor["status"] == "needs_review"
    v_res_id = ex_vendor["result"]["id"]

    rev_vendor = api.client.post(
        f"/api/v1/ai/results/{v_res_id}/review",
        headers=admin.auth,
        json={
            "decision": "edited",
            "edited_output": {
                "requirement_key": "tax_registration",
                "expires_on": "2029-11-30",
            },
            "apply_to_record": True,
        },
    )
    assert rev_vendor.status_code == 200, rev_vendor.text
    assert rev_vendor.json()["apply_status"] == "applied"
    v_detail = api.client.get(f"/api/v1/vendors/{vid}", headers=admin.auth).json()
    tax_item = next(
        i for i in v_detail["checklist"] if i["requirement_key"] == "tax_registration"
    )
    assert tax_item["expires_on"] == "2029-11-30"

    # Execute Contract clause identification & apply via HTTP review API
    j_contract = api.client.post(
        "/api/v1/ai/jobs",
        headers={**admin.auth, "Idempotency-Key": "e2e-c-1"},
        json={
            "task_key": "contract_clause_identification",
            "subject_module": "contracts",
            "subject_id": cid,
            "source_document_ids": [c_doc_id],
        },
    )
    assert j_contract.status_code == 202, j_contract.text
    ex_contract = gw.execute_job(ctx, tid, uuid.UUID(j_contract.json()["id"]))
    assert ex_contract["status"] == "needs_review"
    c_res_id = ex_contract["result"]["id"]

    rev_contract = api.client.post(
        f"/api/v1/ai/results/{c_res_id}/review",
        headers=admin.auth,
        json={"decision": "accepted", "apply_to_record": True, "finding_index": 0},
    )
    assert rev_contract.status_code == 200, rev_contract.text
    assert rev_contract.json()["apply_status"] == "applied"
    c_clauses = api.client.get(f"/api/v1/contracts/{cid}", headers=admin.auth).json()[
        "clauses"
    ]
    assert any(cl["title"] == "Mutual Confidentiality" for cl in c_clauses)

    # Execute Forms validation assistance on submitter's own draft submission (advisory, not_required)
    j_form_ext = api.client.post(
        "/api/v1/ai/jobs",
        headers={**admin.auth, "Idempotency-Key": "e2e-fe-1"},
        json={
            "task_key": "form_validation_assistance",
            "subject_module": "forms",
            "subject_id": draft_sid,
            "source_document_ids": [draft_att_id],
        },
    )
    assert j_form_ext.status_code == 202, j_form_ext.text
    ex_form_ext = gw.execute_job(ctx, tid, uuid.UUID(j_form_ext.json()["id"]))
    assert ex_form_ext["status"] == "succeeded"
    assert ex_form_ext["result"]["human_review_status"] == "not_required"

    # Execute Internal Forms response analysis -> apply_to_record=True rejected with 403 -> review without apply succeeds
    j_form_int = api.client.post(
        "/api/v1/ai/jobs",
        headers={**admin.auth, "Idempotency-Key": "e2e-fi-1"},
        json={
            "task_key": "form_response_analysis",
            "subject_module": "forms",
            "subject_id": int_sid,
            "source_document_ids": [int_att_id],
        },
    )
    assert j_form_int.status_code == 202, j_form_int.text
    ex_form_int = gw.execute_job(ctx, tid, uuid.UUID(j_form_int.json()["id"]))
    assert ex_form_int["status"] == "needs_review"
    f_res_id = ex_form_int["result"]["id"]

    f_apply_reject = api.client.post(
        f"/api/v1/ai/results/{f_res_id}/review",
        headers=admin.auth,
        json={"decision": "accepted", "apply_to_record": True},
    )
    assert f_apply_reject.status_code == 403

    f_review_ok = api.client.post(
        f"/api/v1/ai/results/{f_res_id}/review",
        headers=admin.auth,
        json={"decision": "accepted", "apply_to_record": False},
    )
    assert f_review_ok.status_code == 200
    assert f_review_ok.json()["apply_status"] == "not_applicable"

    # 4. Unified review queue, usage ledger, quota counter & outbox event consistency
    q_all = api.client.get(
        "/api/v1/ai/review-queue?human_review_status=all", headers=admin.auth
    )
    assert q_all.status_code == 200
    q_data = q_all.json()
    assert q_data["total"] == 3
    assert q_data["summary"]["by_module"] == {"vendors": 1, "contracts": 1, "forms": 1}

    usage = api.client.get("/api/v1/ai/usage", headers=admin.auth)
    assert usage.status_code == 200
    assert usage.json()["jobs_reserved"] == 4

    with tenant_session(tid, databases.app, uuid.UUID(admin.user_id)) as s:
        assert s.execute(text("SELECT count(*) FROM ai_usage_ledger")).scalar_one() == 4
        assert (
            s.execute(text("SELECT jobs_reserved FROM ai_quota_counter")).scalar_one()
            == 4
        )
        outbox_types = set(
            s.execute(
                text("SELECT type FROM outbox_event WHERE type LIKE 'ai.%'")
            ).scalars()
        )
        assert {"ai.job.requested", "ai.job.completed", "ai.result.reviewed"}.issubset(
            outbox_types
        )


def test_step18_e2e_isolation_revocation_cancellation_and_staleness(
    api: Api, databases: Any
) -> None:
    _seed_contract_prompts(databases.owner)
    admin_a = api.signup("E2E Tenant A")
    admin_b = api.signup("E2E Tenant B")
    tid_a = uuid.UUID(admin_a.tenant_id)
    ctx = _ctx(databases)

    vid_a, vu_a = _onboard_active_vendor(api, admin_a, "Tenant A Vendor")
    cid_a, c_doc_id, _ = _create_contract_with_doc(api, admin_a, vid_a, databases)

    gw = build_ai_gateway(databases.app)
    gw._private_provider = _CrossModulePrivateProvider({"contract_summary": c_doc_id})

    # 1. Cancel queued job -> execute_job does not reclaim or run provider
    j_cancel = api.client.post(
        "/api/v1/ai/jobs",
        headers={**admin_a.auth, "Idempotency-Key": "e2e-cancel-1"},
        json={
            "task_key": "contract_summary",
            "subject_module": "contracts",
            "subject_id": cid_a,
            "source_document_ids": [c_doc_id],
        },
    )
    assert j_cancel.status_code == 202
    j_cancel_id = j_cancel.json()["id"]
    cancel_resp = api.client.post(
        f"/api/v1/ai/jobs/{j_cancel_id}/cancel", headers=admin_a.auth
    )
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == "cancelled"
    ex_cancel = gw.execute_job(ctx, tid_a, uuid.UUID(j_cancel_id))
    assert ex_cancel["status"] == "cancelled"
    assert len(gw._private_provider.calls) == 0  # type: ignore[attr-defined]

    # 2. Duplicate ai.job.requested outbox row fails closed (ROUTING_CONTEXT_INVALID)
    j_dup = api.client.post(
        "/api/v1/ai/jobs",
        headers={**admin_a.auth, "Idempotency-Key": "e2e-dup-ev-1"},
        json={
            "task_key": "contract_summary",
            "subject_module": "contracts",
            "subject_id": cid_a,
            "source_document_ids": [c_doc_id],
        },
    )
    assert j_dup.status_code == 202
    j_dup_id = j_dup.json()["id"]
    with unscoped_session(databases.owner) as s:
        s.execute(
            text(
                "INSERT INTO outbox_event (id, tenant_id, type, schema_version, payload, correlation_id) "
                "SELECT gen_random_uuid(), tenant_id, type, schema_version, payload, correlation_id "
                "FROM outbox_event WHERE type = 'ai.job.requested' AND payload->>'job_id' = :jid"
            ),
            {"jid": j_dup_id},
        )
    ex_dup = gw.execute_job(ctx, tid_a, uuid.UUID(j_dup_id))
    assert ex_dup["status"] == "failed"
    assert ex_dup["error_code"] == "ROUTING_CONTEXT_INVALID"

    # 3. Document invalidation after result -> GET /results/{id} reports is_stale=True, plus cross-tenant 404 & external 403
    j_ok = api.client.post(
        "/api/v1/ai/jobs",
        headers={**admin_a.auth, "Idempotency-Key": "e2e-stale-doc-1"},
        json={
            "task_key": "contract_summary",
            "subject_module": "contracts",
            "subject_id": cid_a,
            "source_document_ids": [c_doc_id],
        },
    )
    assert j_ok.status_code == 202
    j_ok_id = j_ok.json()["id"]
    ex_ok = gw.execute_job(ctx, tid_a, uuid.UUID(j_ok_id))
    assert ex_ok["status"] == "needs_review"
    res_id = ex_ok["result"]["id"]

    # Cross-tenant 404 & external 403
    assert (
        api.client.get(f"/api/v1/ai/jobs/{j_ok_id}", headers=admin_b.auth).status_code
        == 404
    )
    assert (
        api.client.get(f"/api/v1/ai/results/{res_id}", headers=admin_b.auth).status_code
        == 404
    )
    assert (
        api.client.post(
            f"/api/v1/ai/results/{res_id}/review",
            headers=admin_b.auth,
            json={"decision": "accepted", "apply_to_record": False},
        ).status_code
        == 404
    )
    assert (
        api.client.get("/api/v1/ai/review-queue", headers=vu_a.auth).status_code == 403
    )
    assert (
        api.client.get(f"/api/v1/ai/results/{res_id}", headers=vu_a.auth).status_code
        == 403
    )

    # Upload replacement contract document -> prior doc invalidated -> result detail is_stale=True
    up_new = api.client.post(
        f"/api/v1/contracts/{cid_a}/versions/1/documents",
        headers=admin_a.auth,
        files={"file": ("contract-v2.txt", b"Updated contract text v2", "text/plain")},
    )
    assert up_new.status_code == 201
    det_stale = api.client.get(f"/api/v1/ai/results/{res_id}", headers=admin_a.auth)
    assert det_stale.status_code == 200
    assert det_stale.json()["is_stale"] is True

    # 4. Revoked membership between submit_job and execute_job -> ACTOR_AUTHORIZATION_REVOKED
    j_rev = api.client.post(
        "/api/v1/ai/jobs",
        headers={**admin_a.auth, "Idempotency-Key": "e2e-revoke-1"},
        json={
            "task_key": "contract_summary",
            "subject_module": "contracts",
            "subject_id": cid_a,
            "source_document_ids": [up_new.json()["document_id"]],
        },
    )
    assert j_rev.status_code == 202
    with unscoped_session(databases.owner) as s:
        s.execute(
            text(
                "UPDATE membership SET status = 'suspended' WHERE tenant_id = :tid AND user_id = :uid"
            ),
            {"tid": tid_a, "uid": uuid.UUID(admin_a.user_id)},
        )
    ex_rev = gw.execute_job(ctx, tid_a, uuid.UUID(j_rev.json()["id"]))
    assert ex_rev["status"] == "failed"
    assert ex_rev["error_code"] == "ACTOR_AUTHORIZATION_REVOKED"

    # 5. private_only production fail-closed when no private runtime URL is configured
    with unscoped_session(databases.owner) as s:
        s.execute(
            text(
                "UPDATE membership SET status = 'active' WHERE tenant_id = :tid AND user_id = :uid"
            ),
            {"tid": tid_a, "uid": uuid.UUID(admin_a.user_id)},
        )
    j_fail = api.client.post(
        "/api/v1/ai/jobs",
        headers={**admin_a.auth, "Idempotency-Key": "e2e-priv-fail-1"},
        json={
            "task_key": "contract_summary",
            "subject_module": "contracts",
            "subject_id": cid_a,
            "source_document_ids": [up_new.json()["document_id"]],
        },
    )
    assert j_fail.status_code == 202
    gw_prod = build_ai_gateway(databases.app)
    gw_prod._private_provider = PrivateRuntimeProvider(ctx.settings)
    ex_fail = gw_prod.execute_job(ctx, tid_a, uuid.UUID(j_fail.json()["id"]))
    assert ex_fail["status"] == "failed"
    assert ex_fail["error_code"] == "PRIVATE_RUNTIME_UNAVAILABLE"
