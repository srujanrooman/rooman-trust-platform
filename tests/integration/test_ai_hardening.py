"""Step 18.8 integration tests: routing integrity, atomic leases, redaction, quotas, and detail diagnostics."""

from __future__ import annotations

import json
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import text
from trust.api.ai_wiring import build_ai_gateway
from trust.modules.trust_ai.gateway import QuotaExceededError
from trust.modules.trust_ai.prompts import create_draft_template, publish_template
from trust.modules.trust_ai.providers import (
    ModelRequest,
    ModelResponse,
    ProviderCapabilities,
    ProviderHealth,
)
from trust.platform.authorization.policy import Principal
from trust.platform.context import build_context
from trust.shared.db import tenant_session, unscoped_session
from trust.shared.errors import Conflict
from trust.shared.settings import Settings

from tests.integration.conftest import Api
from tests.integration.test_contracts_ai import _onboard_active_vendor

pytestmark = pytest.mark.integration


class _SpyProvider:
    def __init__(
        self, tier: str, *, delay_event: threading.Event | None = None
    ) -> None:
        self.tier = tier
        self.calls: list[ModelRequest] = []
        self._delay_event = delay_event

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(f"spy-{self.tier}", self.tier, True, 32_768, True)

    def health(self) -> ProviderHealth:
        return ProviderHealth(True, "ok")

    def generate(self, request: ModelRequest) -> ModelResponse:
        self.calls.append(request)
        if self._delay_event is not None:
            self._delay_event.wait(timeout=5.0)
        payload = {
            "task_key": request.task_key,
            "summary": "Summary output",
            "findings": [],
            "citations": [],
            "confidence": 0.9,
        }
        return ModelResponse(
            provider_id=f"spy-{self.tier}",
            model_id="spy-v1",
            model_version="1.0",
            raw_text=json.dumps(payload),
            parsed_json=payload,
            input_tokens=50,
            output_tokens=20,
            latency_ms=5,
            estimated_cost_usd=Decimal(0),
        )


def _seed_prompt(owner_engine: Any, task_key: str) -> None:
    with unscoped_session(owner_engine) as s:
        existing = s.execute(
            text(
                "SELECT id FROM prompt_template WHERE task_key = :k AND status = 'active'"
            ),
            {"k": task_key},
        ).scalar_one_or_none()
        if existing is None:
            tpl = create_draft_template(
                s,
                task_key=task_key,
                system_prompt=f"Task {task_key}",
                user_template="Context: {{subject_context}}\nDocs:\n{{untrusted_documents}}",
            )
            publish_template(s, tpl.id)


def _ctx(databases: Any, *, allow_cloud: bool = True, jobs_limit: int = 500) -> Any:
    return build_context(
        Settings(
            app_env="test",
            jwt_secret="test-secret-please-change-0123456789",
            vault_master_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
            ai_allow_cloud_providers=allow_cloud,
            ai_cloud_provider="openai" if allow_cloud else "none",
            ai_cloud_api_key=SecretStr("sk-test-secret-key-1234567890123456")
            if allow_cloud
            else None,
            ai_cloud_zdr_approved=allow_cloud,
            ai_default_monthly_jobs_limit=jobs_limit,
            ai_worker_lease_ttl_seconds=60,
            ai_provider_timeout_seconds=10.0,
            ai_job_max_retries=1,
        ),
        databases.app,
    )


def _principal(admin: Any) -> Principal:
    return Principal(
        user_id=uuid.UUID(admin.user_id),
        tenant_id=uuid.UUID(admin.tenant_id),
        session_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind="human",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset(
            {
                "ai.job.create",
                "ai.job.read",
                "ai.result.review",
                "vendor.read",
                "contract.read",
            }
        ),
        is_platform_admin=False,
        correlation_id="hardening-test",
    )


def test_sec_routing_integrity_restricted_never_upgrades_and_missing_context_fails_closed(
    api: Api, databases: Any
) -> None:
    _seed_prompt(databases.owner, "missing_document_detection")
    admin = api.signup("Routing Integrity Org")
    tid = uuid.UUID(admin.tenant_id)

    # Enable cloud_allowed on tenant
    assert (
        api.client.put(
            "/api/v1/tenants/current/settings",
            headers=admin.auth,
            json={"ai_routing_policy": "cloud_allowed"},
        ).status_code
        == 200
    )
    vr = api.client.post(
        "/api/v1/vendors",
        headers=admin.auth,
        json={
            "legal_name": "Route Vendor",
            "category": "it",
            "country": "IN",
            "contact_name": "R",
            "contact_email": "r@example.com",
        },
    ).json()

    ctx = _ctx(databases, allow_cloud=True)
    p = _principal(admin)
    gw = build_ai_gateway(databases.app)
    priv = _SpyProvider("private")
    cloud = _SpyProvider("cloud")
    gw._private_provider = priv
    gw._cloud_provider = cloud

    # 1. Restricted job submitted -> execute_job (even with caller default "internal") routes PRIVATE
    j_rest = gw.submit_job(
        ctx,
        p,
        task_key="missing_document_detection",
        subject_module="vendors",
        subject_id=uuid.UUID(vr["id"]),
        source_document_ids=[],
        idempotency_key="rest-1",
        data_classification="restricted",
    )
    ex_rest = gw.execute_job(
        ctx, tid, uuid.UUID(j_rest["id"]), data_classification="internal"
    )
    assert ex_rest["status"] == "needs_review"
    assert len(priv.calls) == 1 and len(cloud.calls) == 0
    assert (
        ex_rest["result"]["provenance"]["routing_decision"]
        == "restricted_data_classification"
    )

    # 2. Internal job submitted under cloud_allowed -> if tenant switches to private_only before exec,
    #    live policy change is respected (routes PRIVATE)
    j_flip = gw.submit_job(
        ctx,
        p,
        task_key="missing_document_detection",
        subject_module="vendors",
        subject_id=uuid.UUID(vr["id"]),
        source_document_ids=[],
        idempotency_key="flip-1",
        data_classification="internal",
    )
    assert (
        api.client.put(
            "/api/v1/tenants/current/settings",
            headers=admin.auth,
            json={"ai_routing_policy": "private_only"},
        ).status_code
        == 200
    )
    ex_flip = gw.execute_job(ctx, tid, uuid.UUID(j_flip["id"]))
    assert ex_flip["status"] == "needs_review"
    assert len(priv.calls) == 2 and len(cloud.calls) == 0

    # Re-enable cloud_allowed -> valid internal job routes CLOUD
    assert (
        api.client.put(
            "/api/v1/tenants/current/settings",
            headers=admin.auth,
            json={"ai_routing_policy": "cloud_allowed"},
        ).status_code
        == 200
    )
    j_cloud = gw.submit_job(
        ctx,
        p,
        task_key="missing_document_detection",
        subject_module="vendors",
        subject_id=uuid.UUID(vr["id"]),
        source_document_ids=[],
        idempotency_key="cloud-ok-1",
        data_classification="internal",
    )
    ex_cloud = gw.execute_job(ctx, tid, uuid.UUID(j_cloud["id"]))
    assert ex_cloud["status"] == "needs_review"
    assert len(cloud.calls) == 1

    # 3. Tampered outbox data_classification (fingerprint mismatch) fails closed
    j_tamper = gw.submit_job(
        ctx,
        p,
        task_key="missing_document_detection",
        subject_module="vendors",
        subject_id=uuid.UUID(vr["id"]),
        source_document_ids=[],
        idempotency_key="tamper-1",
        data_classification="restricted",
    )
    with unscoped_session(databases.owner) as s:
        s.execute(
            text(
                "UPDATE outbox_event SET payload = jsonb_set(payload, '{data_classification}', '\"internal\"') "
                "WHERE type = 'ai.job.requested' AND payload->>'job_id' = :jid"
            ),
            {"jid": j_tamper["id"]},
        )
    ex_tamper = gw.execute_job(ctx, tid, uuid.UUID(j_tamper["id"]))
    assert ex_tamper["status"] == "failed"
    assert ex_tamper["error_code"] == "ROUTING_CONTEXT_INVALID"

    # 4. Missing outbox event fails closed
    j_missing = gw.submit_job(
        ctx,
        p,
        task_key="missing_document_detection",
        subject_module="vendors",
        subject_id=uuid.UUID(vr["id"]),
        source_document_ids=[],
        idempotency_key="missing-ev-1",
        data_classification="internal",
    )
    with unscoped_session(databases.owner) as s:
        s.execute(
            text(
                "DELETE FROM outbox_event WHERE type = 'ai.job.requested' AND payload->>'job_id' = :jid"
            ),
            {"jid": j_missing["id"]},
        )
    ex_missing = gw.execute_job(ctx, tid, uuid.UUID(j_missing["id"]))
    assert ex_missing["status"] == "failed"
    assert ex_missing["error_code"] == "ROUTING_CONTEXT_INVALID"


def test_sec_atomic_worker_leases_expiry_fencing_and_retry_exhaustion(
    api: Api, databases: Any
) -> None:
    _seed_prompt(databases.owner, "missing_document_detection")
    admin = api.signup("Lease Org")
    tid = uuid.UUID(admin.tenant_id)
    vr = api.client.post(
        "/api/v1/vendors",
        headers=admin.auth,
        json={
            "legal_name": "Lease Vendor",
            "category": "it",
            "country": "IN",
            "contact_name": "L",
            "contact_email": "l@example.com",
        },
    ).json()
    ctx = _ctx(databases, allow_cloud=False)
    p = _principal(admin)
    gw = build_ai_gateway(databases.app)

    # 1. Concurrent claim on one queued job: only 1 worker executes provider
    gate = threading.Event()
    spy = _SpyProvider("private", delay_event=gate)
    gw._private_provider = spy
    j1 = gw.submit_job(
        ctx,
        p,
        task_key="missing_document_detection",
        subject_module="vendors",
        subject_id=uuid.UUID(vr["id"]),
        source_document_ids=[],
        idempotency_key="lease-conc-1",
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(gw.execute_job, ctx, tid, uuid.UUID(j1["id"]), worker_id="w1")
        # Wait briefly so w1 holds active running lease before releasing gate
        threading.Event().wait(0.3)
        f2 = pool.submit(gw.execute_job, ctx, tid, uuid.UUID(j1["id"]), worker_id="w2")
        r2 = f2.result(timeout=10)
        gate.set()
        r1 = f1.result(timeout=10)
    assert len(spy.calls) == 1
    assert r1["status"] == "needs_review"
    assert r2["status"] == "running"

    # Terminal job cannot be reclaimed
    r3 = gw.execute_job(ctx, tid, uuid.UUID(j1["id"]), worker_id="w3")
    assert r3["status"] == "needs_review"
    assert len(spy.calls) == 1

    # 2. Lease expiry + stale worker fencing + retry exhaustion
    j2 = gw.submit_job(
        ctx,
        p,
        task_key="missing_document_detection",
        subject_module="vendors",
        subject_id=uuid.UUID(vr["id"]),
        source_document_ids=[],
        idempotency_key="lease-exp-1",
    )
    j2_id = uuid.UUID(j2["id"])
    # Simulate crashed worker holding an expired lease (attempt_count=1 < max_attempts=2)
    past = datetime.now(UTC) - timedelta(minutes=10)
    with unscoped_session(databases.owner) as s:
        s.execute(
            text(
                "UPDATE ai_job SET status = 'running', locked_by = 'w-stale:abc', "
                "lease_expires_at = :past, attempt_count = 1 WHERE id = :jid"
            ),
            {"past": past, "jid": j2_id},
        )
    # renew_lease rejects expired/wrong token
    assert gw.renew_lease(ctx, tid, j2_id, "w-stale:abc") is False

    # Recovery worker reclaims expired lease and succeeds (attempt_count=2)
    gw._private_provider = _SpyProvider("private")
    rec = gw.execute_job(ctx, tid, j2_id, worker_id="w-recovery")
    assert rec["status"] == "needs_review"

    # Retry exhaustion: expired lease when attempt_count >= max_attempts (2) fails with MAX_RETRIES_EXCEEDED
    j3 = gw.submit_job(
        ctx,
        p,
        task_key="missing_document_detection",
        subject_module="vendors",
        subject_id=uuid.UUID(vr["id"]),
        source_document_ids=[],
        idempotency_key="lease-exhaust-1",
    )
    j3_id = uuid.UUID(j3["id"])
    with unscoped_session(databases.owner) as s:
        s.execute(
            text(
                "UPDATE ai_job SET status = 'running', locked_by = 'w-old:xyz', "
                "lease_expires_at = :past, attempt_count = 2 WHERE id = :jid"
            ),
            {"past": past, "jid": j3_id},
        )
    ex_max = gw.execute_job(ctx, tid, j3_id, worker_id="w-sweeper")
    assert ex_max["status"] == "failed"
    assert ex_max["error_code"] == "MAX_RETRIES_EXCEEDED"

    # 3. Stale worker whose lease expired during slow provider call cannot persist result
    j4 = gw.submit_job(
        ctx,
        p,
        task_key="missing_document_detection",
        subject_module="vendors",
        subject_id=uuid.UUID(vr["id"]),
        source_document_ids=[],
        idempotency_key="lease-fenced-1",
    )
    j4_id = uuid.UUID(j4["id"])

    class _ExpireOwnLeaseProvider(_SpyProvider):
        def generate(self, request: ModelRequest) -> ModelResponse:
            with unscoped_session(databases.owner) as s:
                s.execute(
                    text("UPDATE ai_job SET lease_expires_at = :past WHERE id = :jid"),
                    {"past": datetime.now(UTC) - timedelta(seconds=5), "jid": j4_id},
                )
            return super().generate(request)

    gw._private_provider = _ExpireOwnLeaseProvider("private")
    with pytest.raises(Conflict, match="lease"):
        gw.execute_job(ctx, tid, j4_id, worker_id="w-slow")
    with tenant_session(tid, databases.app, uuid.UUID(admin.user_id)) as s:
        assert (
            s.execute(
                text("SELECT count(*) FROM ai_result WHERE job_id = :jid"),
                {"jid": j4_id},
            ).scalar_one()
            == 0
        )
        assert (
            s.execute(
                text("SELECT count(*) FROM ai_usage_ledger WHERE job_id = :jid"),
                {"jid": j4_id},
            ).scalar_one()
            == 0
        )
        assert (
            s.execute(
                text(
                    "SELECT count(*) FROM outbox_event WHERE type = 'ai.job.completed' "
                    "AND payload->>'job_id' = :jid"
                ),
                {"jid": str(j4_id)},
            ).scalar_one()
            == 0
        )

    # 4. Pre-provider lease renewal extends lease_expires_at and bounds timeout
    j5 = gw.submit_job(
        ctx,
        p,
        task_key="missing_document_detection",
        subject_module="vendors",
        subject_id=uuid.UUID(vr["id"]),
        source_document_ids=[],
        idempotency_key="lease-renew-pre-1",
    )
    j5_id = uuid.UUID(j5["id"])
    observed_timeouts: list[float] = []

    class _ObserveLeaseProvider(_SpyProvider):
        def generate(self, request: ModelRequest) -> ModelResponse:
            observed_timeouts.append(request.timeout_seconds)
            with unscoped_session(databases.owner) as s:
                exp = s.execute(
                    text("SELECT lease_expires_at FROM ai_job WHERE id = :jid"),
                    {"jid": j5_id},
                ).scalar_one()
                assert exp is not None
                assert exp > datetime.now(UTC) + timedelta(seconds=50)
            return super().generate(request)

    gw._private_provider = _ObserveLeaseProvider("private")
    r5 = gw.execute_job(ctx, tid, j5_id, worker_id="w-renew")
    assert r5["status"] == "needs_review"
    assert len(observed_timeouts) == 1
    assert 0.0 < observed_timeouts[0] <= ctx.settings.ai_provider_timeout_seconds

    # 5. Lost/expired lease right before provider execution aborts without calling provider
    j6 = gw.submit_job(
        ctx,
        p,
        task_key="missing_document_detection",
        subject_module="vendors",
        subject_id=uuid.UUID(vr["id"]),
        source_document_ids=[],
        idempotency_key="lease-lost-pre-1",
    )
    j6_id = uuid.UUID(j6["id"])
    never_called = _SpyProvider("private")
    gw._private_provider = never_called
    orig_renew = gw._renew_lease_at

    def _fail_renew(*_args: Any, **_kwargs: Any) -> None:
        return None

    gw._renew_lease_at = _fail_renew  # type: ignore[method-assign]
    try:
        with pytest.raises(Conflict, match="lease"):
            gw.execute_job(ctx, tid, j6_id, worker_id="w-lost-pre")
    finally:
        gw._renew_lease_at = orig_renew  # type: ignore[method-assign]
    assert len(never_called.calls) == 0

    # 6. Insufficient remaining lease time after safety margin fails closed without calling provider
    import trust.modules.trust_ai.gateway as gateway_mod

    j7 = gw.submit_job(
        ctx,
        p,
        task_key="missing_document_detection",
        subject_module="vendors",
        subject_id=uuid.UUID(vr["id"]),
        source_document_ids=[],
        idempotency_key="lease-insufficient-1",
    )
    j7_id = uuid.UUID(j7["id"])
    orig_margin = gateway_mod._LEASE_SAFETY_MARGIN_SECONDS
    gateway_mod._LEASE_SAFETY_MARGIN_SECONDS = 120.0
    try:
        r7 = gw.execute_job(ctx, tid, j7_id, worker_id="w-short-ttl")
    finally:
        gateway_mod._LEASE_SAFETY_MARGIN_SECONDS = orig_margin
    assert r7["status"] == "failed"
    assert r7["error_code"] == "INSUFFICIENT_LEASE_TIME"
    assert len(never_called.calls) == 0


def test_sec_cloud_redaction_subject_context_and_first_use_quota_concurrency_and_detail_diag(
    api: Api, databases: Any
) -> None:
    _seed_prompt(databases.owner, "contract_summary")
    admin = api.signup("Redaction Quota Org")
    tid = uuid.UUID(admin.tenant_id)
    assert (
        api.client.put(
            "/api/v1/tenants/current/settings",
            headers=admin.auth,
            json={"ai_routing_policy": "cloud_allowed"},
        ).status_code
        == 200
    )

    vid, _ = _onboard_active_vendor(api, admin, "Redaction Vendor")
    cr_resp = api.client.post(
        "/api/v1/contracts",
        headers=admin.auth,
        json={
            "vendor_id": vid,
            "title": "MSA with secret sk-contractsecret1234567890",
            "contract_type": "msa",
            "body_text": "Body text",
            "parties": [{"party_kind": "organization", "name": "Acme"}],
        },
    )
    assert cr_resp.status_code == 201, cr_resp.text
    cr = cr_resp.json()

    # 1. Cloud redaction redacts both doc_text and subject_context without mutating DB
    ctx_cloud = _ctx(databases, allow_cloud=True, jobs_limit=3)
    p = _principal(admin)
    gw = build_ai_gateway(databases.app)
    cloud_spy = _SpyProvider("cloud")
    gw._cloud_provider = cloud_spy
    j_red = gw.submit_job(
        ctx_cloud,
        p,
        task_key="contract_summary",
        subject_module="contracts",
        subject_id=uuid.UUID(cr["id"]),
        source_document_ids=[],
        idempotency_key="red-1",
    )
    ex_red = gw.execute_job(
        ctx_cloud,
        tid,
        uuid.UUID(j_red["id"]),
        untrusted_context="Doc secret Bearer docsecret1234567890abcdef",
    )
    assert ex_red["status"] == "needs_review"
    sent_prompt = cloud_spy.calls[0].user_prompt
    assert "sk-contractsecret1234567890" not in sent_prompt
    assert "docsecret1234567890abcdef" not in sent_prompt
    assert ex_red["result"]["provenance"]["redactions"]["BEARER_OR_KEY"] == 2
    assert (
        api.client.get(f"/api/v1/contracts/{cr['id']}", headers=admin.auth).json()[
            "title"
        ]
        == "MSA with secret sk-contractsecret1234567890"
    )

    # 2. First-use concurrent quota reservation on a fresh tenant with no ai_quota_counter row
    admin_q = api.signup("Fresh Quota Org")
    tid_q = uuid.UUID(admin_q.tenant_id)
    vr_q = api.client.post(
        "/api/v1/vendors",
        headers=admin_q.auth,
        json={
            "legal_name": "Q Vendor",
            "category": "it",
            "country": "IN",
            "contact_name": "Q",
            "contact_email": "q@example.com",
        },
    ).json()
    p_q = _principal(admin_q)

    def _submit_q(idx: int) -> str:
        try:
            gw.submit_job(
                ctx_cloud,
                p_q,
                task_key="missing_document_detection",
                subject_module="vendors",
                subject_id=uuid.UUID(vr_q["id"]),
                source_document_ids=[],
                idempotency_key=f"q-conc-{idx}",
            )
            return "ok"
        except QuotaExceededError:
            return "quota"

    with ThreadPoolExecutor(max_workers=5) as pool:
        outcomes = [f.result() for f in [pool.submit(_submit_q, i) for i in range(5)]]
    assert outcomes.count("ok") == 3
    assert outcomes.count("quota") == 2
    with tenant_session(tid_q, databases.app, uuid.UUID(admin_q.user_id)) as s:
        assert (
            s.execute(text("SELECT count(*) FROM ai_quota_counter")).scalar_one() == 1
        )
        assert (
            s.execute(text("SELECT jobs_reserved FROM ai_quota_counter")).scalar_one()
            == 3
        )

    # 3. Invalid & not_required results: readable via GET /results/{id}, excluded from queue, rejected on review
    class _InvalidProvider(_SpyProvider):
        def generate(self, request: ModelRequest) -> ModelResponse:
            bad = {"task_key": "wrong_task"}
            return ModelResponse(
                "mock", "m1", "1", json.dumps(bad), bad, 10, 5, 1, Decimal(0)
            )

    gw._cloud_provider = _InvalidProvider("cloud")
    j_inv = gw.submit_job(
        ctx_cloud,
        p,
        task_key="contract_summary",
        subject_module="contracts",
        subject_id=uuid.UUID(cr["id"]),
        source_document_ids=[],
        idempotency_key="inv-diag-1",
    )
    ex_inv = gw.execute_job(ctx_cloud, tid, uuid.UUID(j_inv["id"]))
    assert ex_inv["status"] == "rejected_invalid"
    inv_res_id = ex_inv["result"]["id"]

    det_inv = api.client.get(f"/api/v1/ai/results/{inv_res_id}", headers=admin.auth)
    assert det_inv.status_code == 200
    assert det_inv.json()["validation_status"] == "invalid"
    assert det_inv.json()["human_review_status"] == "not_required"
    q_all = api.client.get(
        "/api/v1/ai/review-queue?human_review_status=all", headers=admin.auth
    ).json()
    assert inv_res_id not in [it["result_id"] for it in q_all["items"]]
    r_rev_inv = api.client.post(
        f"/api/v1/ai/results/{inv_res_id}/review",
        headers=admin.auth,
        json={"decision": "accepted", "apply_to_record": False},
    )
    assert r_rev_inv.status_code == 409
