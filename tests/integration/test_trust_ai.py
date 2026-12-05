"""Step 18.2 integration tests: Trust AI Gateway, idempotency, quotas, routing, immutability, RLS."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from trust.modules.trust_ai.gateway import AIGateway
from trust.modules.trust_ai.prompts import create_draft_template, publish_template
from trust.modules.trust_ai.providers import (
    DeterministicRuleProvider,
    PrivateRuntimeProvider,
)
from trust.platform.context import build_context
from trust.shared.db import tenant_session, unscoped_session
from trust.shared.settings import Settings

from tests.integration.conftest import Account, Api

pytestmark = pytest.mark.integration


def _invite_member(api: Api, admin: Account, role: str) -> Account:
    return api.invite_and_accept(admin, [role])


def _create_vendor(api: Api, admin: Account, name: str = "AI Test Vendor") -> str:
    r = api.client.post(
        "/api/v1/vendors",
        headers=admin.auth,
        json={
            "legal_name": name,
            "country": "IN",
            "category": "it",
            "contact_name": "Vendor Contact",
            "contact_email": "vendor.contact@example.com",
        },
    )
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


def test_ai_job_idempotency_isolation_and_vault_exclusion(api: Api, databases) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup("AI Org A")
    co = api.provision_compliance_officer(databases, admin)
    vendor_id = _create_vendor(api, admin)

    # Missing Idempotency-Key -> 422
    r_missing = api.client.post(
        "/api/v1/ai/jobs",
        headers=admin.auth,
        json={
            "task_key": "vendor_document_extraction",
            "subject_module": "vendors",
            "subject_id": vendor_id,
        },
    )
    assert r_missing.status_code == 422

    # Vault exclusion -> 403
    r_vault = api.client.post(
        "/api/v1/ai/jobs",
        headers={**admin.auth, "Idempotency-Key": "vault-block-1"},
        json={
            "task_key": "vendor_document_extraction",
            "subject_module": "vault",
            "subject_id": str(uuid.uuid4()),
        },
    )
    assert r_vault.status_code == 403

    # Valid submission
    payload = {
        "task_key": "vendor_document_extraction",
        "subject_module": "vendors",
        "subject_id": vendor_id,
    }
    r1 = api.client.post(
        "/api/v1/ai/jobs",
        headers={**admin.auth, "Idempotency-Key": "idem-key-1"},
        json=payload,
    )
    assert r1.status_code == 202, r1.text
    job_id = r1.json()["id"]
    assert r1.json()["routing_policy"] == "private_only"
    assert r1.json()["status"] == "queued"

    # Same user, same key, same payload -> returns same job
    r2 = api.client.post(
        "/api/v1/ai/jobs",
        headers={**admin.auth, "Idempotency-Key": "idem-key-1"},
        json=payload,
    )
    assert r2.status_code == 202
    assert r2.json()["id"] == job_id

    # Same user, same key, different payload -> 409
    r_mismatch = api.client.post(
        "/api/v1/ai/jobs",
        headers={**admin.auth, "Idempotency-Key": "idem-key-1"},
        json={**payload, "data_classification": "restricted"},
    )
    assert r_mismatch.status_code == 409

    # Different user in same tenant, same key -> 409 (no cross-user job disclosure)
    r_other_user = api.client.post(
        "/api/v1/ai/jobs",
        headers={**co.auth, "Idempotency-Key": "idem-key-1"},
        json=payload,
    )
    assert r_other_user.status_code == 409

    # Cross-tenant isolation: Tenant B cannot read Tenant A's job
    admin_b = api.signup("AI Org B")
    r_cross = api.client.get(f"/api/v1/ai/jobs/{job_id}", headers=admin_b.auth)
    assert r_cross.status_code == 404


def test_quota_enforcement_and_tenant_ai_routing_setting(api: Api, databases) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup("Quota Org")
    vendor_id = _create_vendor(api, admin)

    # Default ai_routing_policy is private_only
    cur = api.client.get("/api/v1/tenants/current", headers=admin.auth)
    assert cur.status_code == 200
    assert cur.json()["ai_routing_policy"] == "private_only"

    # Invalid ai_routing_policy -> 422
    bad = api.client.put(
        "/api/v1/tenants/current/settings",
        headers=admin.auth,
        json={"ai_routing_policy": "open_internet"},
    )
    assert bad.status_code == 422

    # Valid update to cloud_allowed
    upd = api.client.put(
        "/api/v1/tenants/current/settings",
        headers=admin.auth,
        json={"ai_routing_policy": "cloud_allowed"},
    )
    assert upd.status_code == 200
    assert upd.json()["ai_routing_policy"] == "cloud_allowed"

    # First job creates quota row, then tighten limit to 1 and verify 429
    r1 = api.client.post(
        "/api/v1/ai/jobs",
        headers={**admin.auth, "Idempotency-Key": "q-1"},
        json={
            "task_key": "missing_document_detection",
            "subject_module": "vendors",
            "subject_id": vendor_id,
        },
    )
    assert r1.status_code == 202

    with databases.owner.begin() as c:
        c.execute(
            text("UPDATE ai_quota_counter SET jobs_limit = 1 WHERE tenant_id = :t"),
            {"t": uuid.UUID(admin.tenant_id)},
        )

    r2 = api.client.post(
        "/api/v1/ai/jobs",
        headers={**admin.auth, "Idempotency-Key": "q-2"},
        json={
            "task_key": "missing_document_detection",
            "subject_module": "vendors",
            "subject_id": vendor_id,
        },
    )
    assert r2.status_code == 429


def test_prompt_immutability_worker_rehydration_and_fail_closed(
    api: Api, databases
) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup("Exec Org")
    co = api.provision_compliance_officer(databases, admin)
    vendor_id = _create_vendor(api, admin)

    # Create & publish immutable prompt template
    with unscoped_session(databases.owner) as s:
        tpl = create_draft_template(
            s,
            task_key="vendor_document_extraction",
            system_prompt="Extract structured vendor fields only.",
            user_template="Subject: {{subject_context}}\n{{untrusted_documents}}",
        )
        tpl = publish_template(s, tpl.id)
        tpl_id = tpl.id

    # Published prompt_template cannot be mutated or deleted
    with pytest.raises(DBAPIError), databases.owner.begin() as c:
        c.execute(
            text("UPDATE prompt_template SET system_prompt = 'tampered' WHERE id = :i"),
            {"i": tpl_id},
        )
    with pytest.raises(DBAPIError), databases.owner.begin() as c:
        c.execute(text("DELETE FROM prompt_template WHERE id = :i"), {"i": tpl_id})

    # Submit job as co
    r = api.client.post(
        "/api/v1/ai/jobs",
        headers={**co.auth, "Idempotency-Key": "exec-1"},
        json={
            "task_key": "vendor_document_extraction",
            "subject_module": "vendors",
            "subject_id": vendor_id,
        },
    )
    assert r.status_code == 202
    job_id = uuid.UUID(r.json()["id"])

    # Fail-closed when private_only has unconfigured private runtime
    ctx = build_context(Settings(env="test"), engine=databases.app)
    gw_fail = AIGateway(private_provider=PrivateRuntimeProvider(Settings(env="test")))
    res_fail = gw_fail.execute_job(ctx, uuid.UUID(admin.tenant_id), job_id)
    assert res_fail["status"] == "failed"
    assert res_fail["error_code"] == "PRIVATE_RUNTIME_UNAVAILABLE"

    # Submit another job and execute with DeterministicRuleProvider
    r2 = api.client.post(
        "/api/v1/ai/jobs",
        headers={**co.auth, "Idempotency-Key": "exec-2"},
        json={
            "task_key": "vendor_document_extraction",
            "subject_module": "vendors",
            "subject_id": vendor_id,
        },
    )
    assert r2.status_code == 202
    job2_id = uuid.UUID(r2.json()["id"])

    gw_ok = AIGateway(private_provider=DeterministicRuleProvider())
    res_ok = gw_ok.execute_job(
        ctx,
        uuid.UUID(admin.tenant_id),
        job2_id,
        untrusted_context="GSTIN: 29ABCDE1234F1Z5",
    )
    assert res_ok["status"] == "needs_review"
    assert res_ok["result"]["validation_status"] == "valid"
    assert res_ok["result"]["provenance"]["prompt_template_id"] == str(tpl_id)

    # Append-only ai_usage_ledger cannot be updated or deleted
    with pytest.raises(DBAPIError), databases.owner.begin() as c:
        c.execute(text("UPDATE ai_usage_ledger SET input_tokens = 9999"))
    with pytest.raises(DBAPIError), databases.owner.begin() as c:
        c.execute(text("DELETE FROM ai_usage_ledger"))

    # Worker actor rehydration: if co is suspended, queued job fails ACTOR_AUTHORIZATION_REVOKED
    r3 = api.client.post(
        "/api/v1/ai/jobs",
        headers={**co.auth, "Idempotency-Key": "exec-3"},
        json={
            "task_key": "vendor_document_extraction",
            "subject_module": "vendors",
            "subject_id": vendor_id,
        },
    )
    assert r3.status_code == 202
    job3_id = uuid.UUID(r3.json()["id"])

    with databases.owner.begin() as c:
        c.execute(
            text(
                "UPDATE membership SET status = 'suspended' WHERE user_id = :u AND tenant_id = :t"
            ),
            {"u": uuid.UUID(co.user_id), "t": uuid.UUID(admin.tenant_id)},
        )

    res_revoked = gw_ok.execute_job(ctx, uuid.UUID(admin.tenant_id), job3_id)
    assert res_revoked["status"] == "failed"
    assert res_revoked["error_code"] == "ACTOR_AUTHORIZATION_REVOKED"


def test_cross_tenant_rls_all_seven_tables_and_concurrent_quotas(
    api: Api, databases
) -> None:  # type: ignore[no-untyped-def]
    from concurrent.futures import ThreadPoolExecutor

    admin_a = api.signup("RLS AI A")
    admin_b = api.signup("RLS AI B")
    ta = uuid.UUID(admin_a.tenant_id)
    tb = uuid.UUID(admin_b.tenant_id)
    vendor_a = _create_vendor(api, admin_a, "RLS Vendor A")

    # Concurrent quota reservations at boundary (jobs_limit = 2, 4 racing threads)
    r_init = api.client.post(
        "/api/v1/ai/jobs",
        headers={**admin_a.auth, "Idempotency-Key": "conc-0"},
        json={
            "task_key": "missing_document_detection",
            "subject_module": "vendors",
            "subject_id": vendor_a,
        },
    )
    assert r_init.status_code == 202
    with databases.owner.begin() as c:
        c.execute(
            text("UPDATE ai_quota_counter SET jobs_limit = 3 WHERE tenant_id = :t"),
            {"t": ta},
        )

    def _submit(idx: int) -> int:
        res = api.client.post(
            "/api/v1/ai/jobs",
            headers={**admin_a.auth, "Idempotency-Key": f"conc-{idx}"},
            json={
                "task_key": "missing_document_detection",
                "subject_module": "vendors",
                "subject_id": vendor_a,
            },
        )
        return res.status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(_submit, range(1, 5)))
    assert statuses.count(202) == 2
    assert statuses.count(429) == 2

    # Verify Tenant B (runtime role trust_app) sees 0 rows and cannot write into Tenant A across all 7 tables
    with tenant_session(tb, databases.app) as sb:
        for tbl in (
            "ai_job",
            "ai_result",
            "ai_review",
            "ai_quota_counter",
            "ai_usage_ledger",
            "document_extraction",
            "document_chunk",
        ):
            cnt = sb.execute(text(f"SELECT count(*) FROM {tbl}")).scalar_one()
            assert cnt == 0
        with pytest.raises(DBAPIError):
            sb.execute(
                text(
                    "INSERT INTO ai_quota_counter (tenant_id, period_key, jobs_limit, tokens_limit) "
                    "VALUES (:t, '2026-12', 10, 1000)"
                ),
                {"t": ta},
            )


def test_lost_authz_before_idempotent_replay_and_outbox_atomicity(
    api: Api, databases
) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup("AuthZ Replay Org")
    co = api.provision_compliance_officer(databases, admin)
    vendor_id = _create_vendor(api, admin)

    payload = {
        "task_key": "missing_document_detection",
        "subject_module": "vendors",
        "subject_id": vendor_id,
    }
    r1 = api.client.post(
        "/api/v1/ai/jobs",
        headers={**co.auth, "Idempotency-Key": "replay-1"},
        json=payload,
    )
    assert r1.status_code == 202
    job_id = uuid.UUID(r1.json()["id"])

    # Verify outbox_event was atomically created for ai.job.requested
    with databases.owner.connect() as c:
        ev_cnt = c.execute(
            text(
                "SELECT count(*) FROM outbox_event WHERE tenant_id = :t "
                "AND type = 'ai.job.requested' AND payload->>'job_id' = :j"
            ),
            {"t": uuid.UUID(admin.tenant_id), "j": str(job_id)},
        ).scalar_one()
        assert ev_cnt == 1

    # Remove ai.job.create permission from co (switch to auditor) -> replay must fail 403
    with databases.owner.begin() as c:
        c.execute(
            text(
                "DELETE FROM membership_role mr USING membership m "
                "WHERE mr.membership_id = m.id AND m.user_id = :u AND m.tenant_id = :t"
            ),
            {"u": uuid.UUID(co.user_id), "t": uuid.UUID(admin.tenant_id)},
        )

    r_lost = api.client.post(
        "/api/v1/ai/jobs",
        headers={**co.auth, "Idempotency-Key": "replay-1"},
        json=payload,
    )
    assert r_lost.status_code == 403
