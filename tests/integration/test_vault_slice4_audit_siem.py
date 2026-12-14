"""Vault Slice 4 integration tests: SecurityEvent chain, redaction, CSV/PDF/CEF exports, Rooman Mail alerts, SIEM & RLS."""

from __future__ import annotations

import io
import json
import uuid

import httpx
import pytest
from pypdf import PdfReader
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError
from tests.integration.conftest import Api

from trust.platform.authorization.policy import Principal
from trust.platform.integrations.service import verify_signed_webhook
from trust.platform.security_audit.service import emit_security_event
from trust.platform.security_audit.siem import retry_siem_deliveries

pytestmark = pytest.mark.integration


def test_vault_slice4_audit_exports_alerts_siem_and_isolation(api: Api, databases) -> None:  # type: ignore[no-untyped-def]
    admin_a = api.signup("Vault Slice4 Org A")
    admin_b = api.signup("Vault Slice4 Org B")
    emp_a = api.invite_and_accept(admin_a, ["employee"])

    # 1. Configure Rooman Mail alert preference for scim_token_lifecycle
    pref_res = api.client.put(
        "/api/v1/security-audit/alerts/preferences",
        headers=admin_a.auth,
        json={
            "alert_type": "scim_token_lifecycle",
            "enabled": True,
            "min_severity": "medium",
            "recipients": ["secops-a@rooman.test"],
            "dedup_window_minutes": 15,
        },
    )
    assert pref_res.status_code == 200, pref_res.text

    # Employee cannot configure alerts or export audit reports
    assert (
        api.client.put(
            "/api/v1/security-audit/alerts/preferences",
            headers=emp_a.auth,
            json={
                "alert_type": "scim_token_lifecycle",
                "enabled": True,
                "min_severity": "medium",
                "recipients": ["x@y.test"],
            },
        ).status_code
        == 403
    )
    assert (
        api.client.post(
            "/api/v1/security-audit/exports",
            headers=emp_a.auth,
            json={"format": "csv"},
        ).status_code
        == 403
    )

    # 2. Trigger SCIM token creation & rotation -> emits SecurityEvents + deduplicates mail alert
    t1 = api.client.post(
        "/api/v1/enterprise-identity/scim-tokens",
        headers=admin_a.auth,
        json={"name": "Alert Trigger Token"},
    )
    assert t1.status_code == 201
    t2 = api.client.post(
        "/api/v1/enterprise-identity/scim-tokens",
        headers=admin_a.auth,
        json={"name": "Alert Trigger Token 2"},
    )
    assert t2.status_code == 201

    deliveries = api.client.get(
        "/api/v1/security-audit/alerts/deliveries", headers=admin_a.auth
    ).json()["items"]
    statuses = [d["status"] for d in deliveries]
    assert "sent" in statuses
    assert "deduplicated" in statuses

    # 3. Secret redaction in SecurityEvent + hash-chain integrity + insert-only immutability
    ctx = api.client.app.state.ctx
    ev_out = emit_security_event(
        ctx,
        tenant_id=uuid.UUID(admin_a.tenant_id),
        actor_id=uuid.UUID(admin_a.user_id),
        category="vault",
        action="vault.secret.test_redact",
        severity="high",
        resource_kind="vault_item",
        outcome="ok",
        correlation_id="cid-redact-1",
        metadata={
            "password": "PlaintextPassword123!",
            "secret_value": "TopSecretValue",
            "wrapped_dek": "dek-bytes",
            "raw": "scim_should_be_redacted",
            "safe_note": "ok-to-keep",
        },
    )
    assert ev_out["metadata"]["password"] == "[REDACTED]"
    assert ev_out["metadata"]["secret_value"] == "[REDACTED]"
    assert ev_out["metadata"]["wrapped_dek"] == "[REDACTED]"
    assert ev_out["metadata"]["raw"] == "[REDACTED]"
    assert ev_out["metadata"]["safe_note"] == "ok-to-keep"

    chain_res = api.client.get("/api/v1/security-audit/events/verify-chain", headers=admin_a.auth)
    assert chain_res.status_code == 200
    assert chain_res.json()["valid"] is True

    # Verify trust_app cannot UPDATE or DELETE security_event
    with databases.app.begin() as c:
        c.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"),
            {"t": admin_a.tenant_id},
        )
        with pytest.raises(ProgrammingError):
            c.execute(text("DELETE FROM security_event"))

    # 4. CSV, PDF, JSON, and CEF exports + download + cross-tenant isolation
    csv_exp = api.client.post(
        "/api/v1/security-audit/exports",
        headers=admin_a.auth,
        json={"format": "csv"},
    )
    assert csv_exp.status_code == 201, csv_exp.text
    csv_id = csv_exp.json()["id"]
    csv_dl = api.client.get(
        f"/api/v1/security-audit/exports/{csv_id}/download", headers=admin_a.auth
    )
    assert csv_dl.status_code == 200
    assert "vault.secret.test_redact" in csv_dl.text
    assert "PlaintextPassword123!" not in csv_dl.text

    pdf_exp = api.client.post(
        "/api/v1/security-audit/exports",
        headers=admin_a.auth,
        json={"format": "pdf"},
    )
    assert pdf_exp.status_code == 201
    pdf_dl = api.client.get(
        f"/api/v1/security-audit/exports/{pdf_exp.json()['id']}/download", headers=admin_a.auth
    )
    assert pdf_dl.status_code == 200
    reader = PdfReader(io.BytesIO(pdf_dl.content))
    assert len(reader.pages) == 1

    cef_exp = api.client.post(
        "/api/v1/security-audit/exports",
        headers=admin_a.auth,
        json={"format": "cef"},
    )
    assert cef_exp.status_code == 201
    cef_dl = api.client.get(
        f"/api/v1/security-audit/exports/{cef_exp.json()['id']}/download", headers=admin_a.auth
    )
    assert "CEF:0|Rooman|Trust|1.0|" in cef_dl.text

    # Cross-tenant export download blocked (404)
    assert (
        api.client.get(
            f"/api/v1/security-audit/exports/{csv_id}/download", headers=admin_b.auth
        ).status_code
        == 404
    )

    # Scheduled export creation & execution
    sched_exp = api.client.post(
        "/api/v1/security-audit/exports",
        headers=admin_a.auth,
        json={"format": "json", "schedule_cron": "0 2 * * *"},
    )
    assert sched_exp.status_code == 201
    sched_run = api.client.post(
        "/api/v1/security-audit/exports/run-scheduled", headers=admin_a.auth
    )
    assert sched_run.status_code == 200
    assert sched_run.json()["executed"] >= 1

    # Worker periodic security sweep executes scheduled exports automatically
    from trust.workers.runner import run_periodic_security_sweeps

    sweep_res = run_periodic_security_sweeps(databases.app)
    assert sweep_res["exports_executed"] >= 1

    # 5. SIEM SSRF protection, HMAC signing, replay headers & retry
    ssrf_sub = api.client.post(
        "/api/v1/security-audit/siem/subscriptions",
        headers=admin_a.auth,
        json={"name": "SSRF Target", "url": "http://127.0.0.1:8080/siem", "format": "json"},
    )
    assert ssrf_sub.status_code == 422

    # Insert valid external SIEM subscription directly for MockTransport test
    sub_res = api.client.post(
        "/api/v1/security-audit/siem/subscriptions",
        headers=admin_a.auth,
        json={
            "name": "Rooman SOC SIEM",
            "url": "https://siem.example.com/ingest",
            "format": "json",
            "min_severity": "medium",
        },
    )
    assert sub_res.status_code == 201, sub_res.text
    secret_hmac = sub_res.json()["secret_hmac"]

    received: list[tuple[dict[str, str], bytes]] = []
    attempt_counter = {"n": 0}

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        attempt_counter["n"] += 1
        if attempt_counter["n"] == 1:
            return httpx.Response(503, text="unavailable")
        received.append((dict(request.headers), request.content))
        return httpx.Response(202, text="accepted")

    transport = httpx.MockTransport(_mock_handler)
    emit_security_event(
        ctx,
        tenant_id=uuid.UUID(admin_a.tenant_id),
        actor_id=uuid.UUID(admin_a.user_id),
        category="vault",
        action="vault.siem.test_event",
        severity="high",
        resource_kind="vault_item",
        outcome="ok",
        correlation_id="cid-siem-1",
        siem_transport=transport,
    )

    # First attempt failed (503) -> retry succeeds (202) and HMAC verifies cleanly
    principal_a = Principal(
        user_id=uuid.UUID(admin_a.user_id),
        tenant_id=uuid.UUID(admin_a.tenant_id),
        session_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind="human",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset({"integration.manage", "audit.read"}),
        is_platform_admin=False,
        correlation_id="cid-siem-retry",
    )
    retry_out = retry_siem_deliveries(ctx, principal_a, transport=transport)
    assert retry_out["delivered"] == 1
    assert len(received) == 1
    hdrs, body_bytes = received[0]
    assert verify_signed_webhook(
        secret_hmac,
        int(hdrs["x-rooman-timestamp"]),
        hdrs["x-rooman-event-id"],
        json.loads(body_bytes.decode("utf-8")),
        hdrs["x-rooman-signature"],
    )

    # 6. Dashboard & cross-tenant isolation
    dash_a = api.client.get("/api/v1/security-audit/dashboard", headers=admin_a.auth)
    assert dash_a.status_code == 200
    assert dash_a.json()["summary"]["total_events_7d"] >= 3

    dash_b = api.client.get("/api/v1/security-audit/dashboard", headers=admin_b.auth)
    assert dash_b.status_code == 200
    assert dash_b.json()["summary"]["total_events_7d"] == 0
    assert (
        api.client.get("/api/v1/security-audit/siem/subscriptions", headers=admin_b.auth).json()[
            "items"
        ]
        == []
    )
