"""Step 18.7 integration tests: unified cross-module AI review queue and result detail."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import text
from trust.api.ai_wiring import build_ai_gateway
from trust.modules.forms.ai_adapter import compute_submission_state_hash
from trust.modules.trust_ai.models import AiJob, AiResult
from trust.modules.trust_ai.tasks import TASK_REGISTRY
from trust.platform.authorization.policy import Principal
from trust.platform.context import build_context
from trust.shared.db import tenant_session, unscoped_session
from trust.shared.errors import Conflict
from trust.shared.settings import Settings

from tests.integration.conftest import Api

pytestmark = pytest.mark.integration


def _insert_job_and_result(
    owner_engine: Any,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    task_key: str,
    subject_module: str,
    subject_kind: str,
    subject_id: uuid.UUID,
    source_document_ids: list[str] | None = None,
    validation_status: str = "valid",
    human_review_status: str = "pending",
    apply_status: str = "not_applicable",
    created_at: datetime | None = None,
    provenance_json: dict[str, Any] | None = None,
    output_json: dict[str, Any] | None = None,
) -> tuple[uuid.UUID, uuid.UUID]:
    job_id = uuid.uuid4()
    res_id = uuid.uuid4()
    ts = created_at or datetime.now(UTC)
    with unscoped_session(owner_engine) as s:
        s.add(
            AiJob(
                id=job_id,
                tenant_id=tenant_id,
                task_key=task_key,
                subject_module=subject_module,
                subject_kind=subject_kind,
                subject_id=subject_id,
                source_document_ids=source_document_ids or [],
                requested_by=user_id,
                request_fingerprint=uuid.uuid4().hex + uuid.uuid4().hex,
                routing_policy="private_only",
                status="needs_review"
                if human_review_status == "pending"
                else "succeeded",
                idempotency_key=f"rq-{job_id}",
                created_at=ts,
                completed_at=ts,
            )
        )
        s.flush()
        s.add(
            AiResult(
                id=res_id,
                tenant_id=tenant_id,
                job_id=job_id,
                output_json=output_json
                or {
                    "task_key": task_key,
                    "findings": [{"kind": "note", "detail": "d", "evidence": "e"}],
                    "citations": [],
                    "confidence": 0.9,
                },
                confidence=Decimal("0.9000"),
                validation_status=validation_status,
                human_review_status=human_review_status,
                apply_status=apply_status,
                provenance_json=provenance_json
                or {
                    "provider_id": "mock-private",
                    "model_id": "mock-v1",
                    "model_version": "1.0",
                    "prompt_template_version": 1,
                    "routing_decision": "private_only",
                    "storage_key": "tenants/should-never-be-exposed",
                },
                created_at=ts,
            )
        )
    return job_id, res_id


def test_unified_review_queue_cross_module_filters_pagination_ordering_and_exclusions(
    api: Api, databases: Any
) -> None:
    admin_a = api.signup("Review Queue Org A")
    admin_b = api.signup("Review Queue Org B")
    tid_a = uuid.UUID(admin_a.tenant_id)
    uid_a = uuid.UUID(admin_a.user_id)
    tid_b = uuid.UUID(admin_b.tenant_id)
    uid_b = uuid.UUID(admin_b.user_id)

    t0 = datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC)
    t1 = t0 + timedelta(hours=1)
    t2 = t0 + timedelta(hours=2)

    sub_v = uuid.uuid4()
    sub_c = uuid.uuid4()
    sub_f = uuid.uuid4()

    # 3 pending valid results across vendors, contracts, forms (two share exact timestamp t1 for tie-breaker)
    _, r_v = _insert_job_and_result(
        databases.owner,
        tenant_id=tid_a,
        user_id=uid_a,
        task_key="vendor_document_extraction",
        subject_module="vendors",
        subject_kind="vendor",
        subject_id=sub_v,
        created_at=t1,
    )
    _, r_c = _insert_job_and_result(
        databases.owner,
        tenant_id=tid_a,
        user_id=uid_a,
        task_key="contract_clause_identification",
        subject_module="contracts",
        subject_kind="contract",
        subject_id=sub_c,
        created_at=t1,
    )
    _, r_f = _insert_job_and_result(
        databases.owner,
        tenant_id=tid_a,
        user_id=uid_a,
        task_key="form_response_analysis",
        subject_module="forms",
        subject_kind="form_submission",
        subject_id=sub_f,
        created_at=t2,
    )

    # Historical accepted/applied result
    _, r_hist = _insert_job_and_result(
        databases.owner,
        tenant_id=tid_a,
        user_id=uid_a,
        task_key="vendor_document_extraction",
        subject_module="vendors",
        subject_kind="vendor",
        subject_id=sub_v,
        human_review_status="accepted",
        apply_status="applied",
        created_at=t0,
    )

    # Excluded by default: invalid, not_required, privacy_compliance, and Tenant B
    _, r_invalid = _insert_job_and_result(
        databases.owner,
        tenant_id=tid_a,
        user_id=uid_a,
        task_key="vendor_risk_summary",
        subject_module="vendors",
        subject_kind="vendor",
        subject_id=sub_v,
        validation_status="invalid",
        human_review_status="not_required",
        created_at=t2,
    )
    _, r_not_req = _insert_job_and_result(
        databases.owner,
        tenant_id=tid_a,
        user_id=uid_a,
        task_key="form_validation_assistance",
        subject_module="forms",
        subject_kind="form_submission",
        subject_id=sub_f,
        validation_status="valid",
        human_review_status="not_required",
        created_at=t2,
    )
    _insert_job_and_result(
        databases.owner,
        tenant_id=tid_a,
        user_id=uid_a,
        task_key="evidence_classification",
        subject_module="privacy_compliance",
        subject_kind="compliance_evidence",
        subject_id=uuid.uuid4(),
        created_at=t2,
    )
    _, r_b = _insert_job_and_result(
        databases.owner,
        tenant_id=tid_b,
        user_id=uid_b,
        task_key="vendor_risk_summary",
        subject_module="vendors",
        subject_kind="vendor",
        subject_id=uuid.uuid4(),
        created_at=t2,
    )

    # Default queue: valid + pending across vendors, contracts, forms only
    resp = api.client.get("/api/v1/ai/review-queue", headers=admin_a.auth)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == 3
    assert body["summary"]["by_module"] == {"contracts": 1, "forms": 1, "vendors": 1}
    assert body["summary"]["by_review_status"] == {"pending": 3}

    # Stable ordering: t2 (r_f) first, then t1 sorted by result_id desc
    expected_tie_order = sorted([str(r_v), str(r_c)], reverse=True)
    assert [it["result_id"] for it in body["items"]] == [str(r_f), *expected_tie_order]
    by_id = {it["result_id"]: it for it in body["items"]}
    assert (
        by_id[str(r_v)]["apply_supported"]
        is TASK_REGISTRY["vendor_document_extraction"].apply_supported
    )
    assert (
        by_id[str(r_c)]["apply_supported"]
        is TASK_REGISTRY["contract_clause_identification"].apply_supported
    )
    assert (
        by_id[str(r_f)]["apply_supported"]
        is TASK_REGISTRY["form_response_analysis"].apply_supported
    )

    # Pagination
    p1 = api.client.get(
        "/api/v1/ai/review-queue?limit=2&offset=0", headers=admin_a.auth
    ).json()
    p2 = api.client.get(
        "/api/v1/ai/review-queue?limit=2&offset=2", headers=admin_a.auth
    ).json()
    assert p1["total"] == 3 and len(p1["items"]) == 2
    assert p2["total"] == 3 and len(p2["items"]) == 1
    assert p1["items"][0]["result_id"] == str(r_f)

    # Filters: subject_module, task_key, subject_id, human_review_status=accepted, apply_status, dates
    f_mod = api.client.get(
        "/api/v1/ai/review-queue?subject_module=contracts", headers=admin_a.auth
    ).json()
    assert f_mod["total"] == 1 and f_mod["items"][0]["result_id"] == str(r_c)

    f_hist = api.client.get(
        "/api/v1/ai/review-queue?human_review_status=accepted&apply_status=applied",
        headers=admin_a.auth,
    ).json()
    assert f_hist["total"] == 1 and f_hist["items"][0]["result_id"] == str(r_hist)

    f_sub = api.client.get(
        f"/api/v1/ai/review-queue?subject_id={sub_f}", headers=admin_a.auth
    ).json()
    assert f_sub["total"] == 1 and f_sub["items"][0]["result_id"] == str(r_f)

    f_date = api.client.get(
        "/api/v1/ai/review-queue?date_from=2026-12-01T11:30:00Z", headers=admin_a.auth
    ).json()
    assert f_date["total"] == 1 and f_date["items"][0]["result_id"] == str(r_f)

    # date_to boundary: includes t1 (r_v, r_c) and excludes t2 (r_f)
    f_date_to = api.client.get(
        "/api/v1/ai/review-queue?date_to=2026-12-01T11:00:00Z", headers=admin_a.auth
    ).json()
    assert f_date_to["total"] == 2
    assert [it["result_id"] for it in f_date_to["items"]] == expected_tie_order
    assert f_date_to["summary"]["by_module"] == {"contracts": 1, "vendors": 1}
    assert f_date_to["summary"]["by_review_status"] == {"pending": 2}

    # human_review_status=all: includes valid pending + accepted, excludes invalid & not_required
    f_all = api.client.get(
        "/api/v1/ai/review-queue?human_review_status=all", headers=admin_a.auth
    ).json()
    assert f_all["total"] == 4
    all_ids = [it["result_id"] for it in f_all["items"]]
    assert all_ids == [str(r_f), *expected_tie_order, str(r_hist)]
    assert str(r_invalid) not in all_ids
    assert str(r_not_req) not in all_ids
    assert f_all["summary"]["by_module"] == {"contracts": 1, "forms": 1, "vendors": 2}
    assert f_all["summary"]["by_review_status"] == {"accepted": 1, "pending": 3}

    # Cross-tenant detail returns non-disclosing 404
    r_cross = api.client.get(f"/api/v1/ai/results/{r_b}", headers=admin_a.auth)
    assert r_cross.status_code == 404


def test_review_queue_detail_authz_staleness_provenance_and_concurrency(
    api: Api, databases: Any
) -> None:
    admin = api.signup("Detail Stale Org")
    tid = uuid.UUID(admin.tenant_id)
    uid = uuid.UUID(admin.user_id)

    # External user cannot access queue or result detail (403)
    vr = api.client.post(
        "/api/v1/vendors",
        headers=admin.auth,
        json={
            "legal_name": "Ext Co",
            "category": "IT",
            "country": "in",
            "contact_name": "V",
            "contact_email": "ext@ext.example",
        },
    ).json()
    api.client.post(f"/api/v1/vendors/{vr['id']}/invite", headers=admin.auth)
    c = api.new_client()
    acc = c.post(
        "/api/v1/invitations/accept",
        json={
            "token": api.last_link_token("ext@ext.example"),
            "display_name": "V",
            "password": "correct-horse-battery-42",
        },
    ).json()
    ext_headers = {"Authorization": f"Bearer {acc['access_token']}"}
    assert (
        api.client.get("/api/v1/ai/review-queue", headers=ext_headers).status_code
        == 403
    )

    # Create a real vendor + quarantined document -> live doc check marks detail as stale
    up = api.client.post(
        f"/api/v1/vendors/{vr['id']}/documents",
        headers=admin.auth,
        data={"doc_type": "tax_registration"},
        files={
            "file": (
                "tax.txt",
                b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*",
                "text/plain",
            )
        },
    ).json()
    _, r_vendor = _insert_job_and_result(
        databases.owner,
        tenant_id=tid,
        user_id=uid,
        task_key="vendor_document_extraction",
        subject_module="vendors",
        subject_kind="vendor",
        subject_id=uuid.UUID(vr["id"]),
        source_document_ids=[up["id"]],
    )
    det_v = api.client.get(f"/api/v1/ai/results/{r_vendor}", headers=admin.auth)
    assert det_v.status_code == 200, det_v.text
    dv_json = det_v.json()
    assert dv_json["is_stale"] is True
    assert "storage_key" not in dv_json["provenance"]
    assert "advisory" in dv_json["confidence_advisory_note"].lower()

    # Create a real submitted form -> stale state hash marks detail as stale
    fr = api.client.post(
        "/api/v1/forms",
        headers=admin.auth,
        json={
            "key": f"f_{uuid.uuid4().hex[:6]}",
            "title": "Form",
            "audience": "internal",
            "schema": {
                "sections": [
                    {
                        "key": "s1",
                        "title": "S1",
                        "fields": [
                            {
                                "key": "q1",
                                "label": "Q1",
                                "type": "text",
                                "required": True,
                            }
                        ],
                    }
                ]
            },
        },
    ).json()
    api.client.post(f"/api/v1/forms/{fr['id']}/publish", headers=admin.auth)
    sub = api.client.post(
        f"/api/v1/forms/{fr['id']}/submissions",
        headers=admin.auth,
        json={"answers": {"q1": "a1"}},
    ).json()
    api.client.post(f"/api/v1/form-submissions/{sub['id']}/submit", headers=admin.auth)
    old_hash = compute_submission_state_hash(
        uuid.UUID(sub["form_version_id"]), "submitted", {"q1": "old"}
    )
    _, r_form = _insert_job_and_result(
        databases.owner,
        tenant_id=tid,
        user_id=uid,
        task_key="form_response_analysis",
        subject_module="forms",
        subject_kind="form_submission",
        subject_id=uuid.UUID(sub["id"]),
        provenance_json={"provider_id": "mock", "subject_state_hash": old_hash},
    )
    det_f = api.client.get(f"/api/v1/ai/results/{r_form}", headers=admin.auth).json()
    assert det_f["is_stale"] is True
    assert det_f["apply_supported"] is False

    # Advisory task cannot apply (403); concurrent review yields 1 ok + 1 409 Conflict
    _, r_adv = _insert_job_and_result(
        databases.owner,
        tenant_id=tid,
        user_id=uid,
        task_key="vendor_risk_summary",
        subject_module="vendors",
        subject_kind="vendor",
        subject_id=uuid.UUID(vr["id"]),
    )
    r_bad_apply = api.client.post(
        f"/api/v1/ai/results/{r_adv}/review",
        headers=admin.auth,
        json={"decision": "accepted", "apply_to_record": True},
    )
    assert r_bad_apply.status_code == 403

    ctx = build_context(
        Settings(
            app_env="test",
            jwt_secret="test-secret-please-change-0123456789",
            vault_master_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        ),
        databases.app,
    )
    gw = build_ai_gateway(databases.app)
    p = Principal(
        user_id=uid,
        tenant_id=tid,
        session_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind="human",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset({"ai.result.review"}),
        is_platform_admin=False,
        correlation_id="conc",
    )

    def _rev() -> str:
        try:
            gw.review_result(
                ctx,
                p,
                r_adv,
                decision="accepted",
                reason="looks good",
                apply_to_record=False,
            )
            return "ok"
        except Conflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = sorted([f.result() for f in [pool.submit(_rev), pool.submit(_rev)]])
    assert outcomes == ["conflict", "ok"]

    # Ordered review history appears in detail
    det_adv = api.client.get(f"/api/v1/ai/results/{r_adv}", headers=admin.auth).json()
    assert det_adv["human_review_status"] == "accepted"
    assert len(det_adv["reviews"]) == 1
    assert det_adv["reviews"][0]["reason"] == "looks good"
    with tenant_session(tid, databases.app, uid) as s:
        assert (
            s.execute(
                text("SELECT count(*) FROM ai_review WHERE result_id = :r"),
                {"r": r_adv},
            ).scalar_one()
            == 1
        )
