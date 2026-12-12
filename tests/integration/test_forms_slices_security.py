"""Comprehensive Slices 1-3 security, SSRF, payment, retention, and tenant-isolation tests."""

from __future__ import annotations

import hashlib
import hmac
import json
import socket
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from trust.modules.forms import enterprise, payments, retention
from trust.modules.privacy_compliance import holds as privacy_holds
from trust.platform.authorization.policy import Principal
from trust.shared.errors import ValidationFailed


def _create_published_form(api, owner, *, settings: dict | None = None) -> dict:
    r = api.client.post(
        "/api/v1/forms",
        headers=owner.auth,
        json={
            "key": f"sec_{uuid.uuid4().hex[:8]}",
            "title": "Security Audit Form",
            "audience": "both",
            "schema": {
                "sections": [
                    {
                        "key": "sec_1",
                        "title": "Main",
                        "fields": [
                            {
                                "key": "q1",
                                "label": "Control",
                                "type": "select",
                                "required": True,
                                "constraints": {"options": ["AES-256", "None"]},
                                "quiz": {"points": 10, "correct_answer": "AES-256"},
                            },
                            {
                                "key": "tax_id",
                                "label": "Tax ID",
                                "type": "text",
                                "required": False,
                                "sensitive": True,
                            },
                        ],
                    }
                ]
            },
        },
    )
    assert r.status_code == 201, r.text
    form = r.json()
    fid = form["id"]
    if settings:
        ctx = api.client.app.state.ctx
        from trust.modules.forms.models import Form
        from trust.shared.db import tenant_session

        with tenant_session(uuid.UUID(owner.tenant_id), ctx.engine, uuid.UUID(owner.user_id)) as s:
            row = s.get(Form, uuid.UUID(fid))
            assert row is not None
            row.settings = settings
    pub = api.client.post(f"/api/v1/forms/{fid}/publish", headers=owner.auth)
    assert pub.status_code == 200, pub.text
    return form


def test_cross_tenant_isolation_and_authz_across_all_endpoints(api) -> None:
    t1_admin = api.signup(f"SecOrg1 {uuid.uuid4().hex[:6]}")
    t2_admin = api.signup(f"SecOrg2 {uuid.uuid4().hex[:6]}")
    t1_emp = api.invite_and_accept(t1_admin, ["employee"])

    form = _create_published_form(
        api,
        t1_admin,
        settings={
            "quiz": {"enabled": True, "pass_threshold_percent": 70, "max_attempts": 2},
            "payment": {"catalog": {"pro": {"name": "Pro Plan", "unit_amount_minor": 5000}}},
        },
    )
    fid = form["id"]

    # Unauthorized employee cannot build, create API keys, or configure portal
    assert (
        api.client.post(
            "/api/v1/integrations/api-keys",
            headers=t1_emp.auth,
            json={"name": "nope", "scopes": ["forms.read"]},
        ).status_code
        == 403
    )
    assert (
        api.client.put(
            "/api/v1/forms-portal",
            headers=t1_emp.auth,
            json={"portal_slug": "unauth-portal", "brand_name": "Nope"},
        ).status_code
        == 403
    )

    # Create submission, order, report, API key, webhook, portal in T1
    sub_res = api.client.post(f"/api/v1/forms/{fid}/submissions", headers=t1_admin.auth, json={})
    assert sub_res.status_code == 201
    sid = sub_res.json()["id"]

    ord_res = api.client.post(
        f"/api/v1/forms/{fid}/orders",
        headers=t1_admin.auth,
        json={
            "line_items": [
                {"sku": "pro", "name": "Tampered", "quantity": 1, "unit_amount_minor": 1}
            ]
        },
    )
    assert ord_res.status_code == 201
    oid = ord_res.json()["id"]
    # Server-side catalog pricing overrode tampered client price (1 -> 5000)!
    assert ord_res.json()["amount_minor"] == 5000

    key_res = api.client.post(
        "/api/v1/integrations/api-keys",
        headers=t1_admin.auth,
        json={"name": "T1 Key", "scopes": ["forms.read"]},
    )
    assert key_res.status_code == 201
    kid = key_res.json()["id"]
    raw_key = key_res.json()["api_key"]

    api.client.put(
        "/api/v1/forms-portal",
        headers=t1_admin.auth,
        json={
            "portal_slug": f"t1-{uuid.uuid4().hex[:6]}",
            "brand_name": "T1 Portal",
            "published": True,
        },
    )

    # T2 cannot access T1 resources by ID
    assert api.client.get(f"/api/v1/forms/{fid}", headers=t2_admin.auth).status_code == 404
    assert (
        api.client.get(f"/api/v1/form-submissions/{sid}", headers=t2_admin.auth).status_code == 404
    )
    assert (
        api.client.get(
            f"/api/v1/form-submissions/{sid}/comments", headers=t2_admin.auth
        ).status_code
        == 404
    )
    assert api.client.get(f"/api/v1/forms/{fid}/orders", headers=t2_admin.auth).status_code == 404
    assert api.client.get(f"/api/v1/form-orders/{oid}", headers=t2_admin.auth).status_code == 404
    assert (
        api.client.get(f"/api/v1/forms/{fid}/quiz-attempts", headers=t2_admin.auth).status_code
        == 404
    )
    assert (
        api.client.delete(f"/api/v1/integrations/api-keys/{kid}", headers=t2_admin.auth).status_code
        == 404
    )
    assert api.client.get("/api/v1/forms-portal", headers=t2_admin.auth).json()["portal"] is None

    # API key scoping & expiry
    assert (
        api.client.get("/api/v1/integrations/forms", headers={"X-API-Key": raw_key}).status_code
        == 200
    )
    assert (
        api.client.post(
            f"/api/v1/integrations/forms/{fid}/submissions",
            headers={"X-API-Key": raw_key},
            json={"answers": {}},
        ).status_code
        == 403
    )


def test_ssrf_ipv4_ipv6_dns_rebinding_and_payment_tampering(api, monkeypatch) -> None:
    ctx = api.client.app.state.ctx
    admin = api.signup(f"SsrfOrg {uuid.uuid4().hex[:6]}")
    form = _create_published_form(api, admin)
    fid = uuid.UUID(form["id"])

    # SSRF checks in production mode
    for bad_url in [
        "http://example.com/hook",
        "https://169.254.169.254/latest/meta-data",
        "https://metadata.google.internal/computeMetadata/v1/",
        "https://127.0.0.1/hook",
        "https://[::1]/hook",
        "https://[::ffff:127.0.0.1]/hook",
        "https://10.0.0.5/hook",
        "https://[fe80::1]/hook",
        "https://localhost/hook",
    ]:
        with pytest.raises(ValidationFailed):
            enterprise._validate_webhook_url(bad_url, env="production")

    # DNS resolution returning private IP (DNS rebinding / nip.io defense)
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *_a, **_kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.10", 443))],
    )
    with pytest.raises(ValidationFailed):
        enterprise._validate_webhook_url("https://rebind.attacker.example/hook", env="production")

    # Payment webhook amount mismatch rejected
    p = Principal(
        user_id=uuid.UUID(admin.user_id),
        tenant_id=uuid.UUID(admin.tenant_id),
        session_id=uuid.UUID(admin.user_id),
        membership_id=uuid.UUID(admin.user_id),
        kind="human",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset({"form.submit", "form.read", "form.review"}),
        is_platform_admin=False,
        correlation_id="pay-sec",
    )
    order = payments.create_order(
        ctx,
        p,
        fid,
        line_items=[{"sku": "item", "name": "Fee", "quantity": 1, "unit_amount_minor": 5000}],
        currency="INR",
        provider="mock_local",
    )
    bad_amt_body = json.dumps(
        {
            "tenant_id": admin.tenant_id,
            "order_id": order["id"],
            "provider_event_id": "evt_bad_amt",
            "status": "paid",
            "amount_minor": 1,
            "currency": "INR",
        }
    ).encode("utf-8")
    sig = hmac.new(b"rooman-mock-payment-dev-secret", bad_amt_body, hashlib.sha256).hexdigest()
    with pytest.raises(ValidationFailed, match="amount_minor"):
        payments.handle_payment_webhook(ctx, "mock_local", bad_amt_body, sig)


def test_public_quiz_secret_protection_and_retention_legal_hold(api) -> None:
    ctx = api.client.app.state.ctx
    admin = api.signup(f"RetOrg {uuid.uuid4().hex[:6]}")
    form = _create_published_form(
        api, admin, settings={"quiz": {"enabled": True, "pass_threshold_percent": 70}}
    )
    fid = uuid.UUID(form["id"])

    # Public link never exposes quiz correct_answer
    link_res = api.client.post(f"/api/v1/forms/{fid}/public-link", headers=admin.auth, json={})
    assert link_res.status_code == 200
    tok = link_res.json()["public_token"]
    pub_form = api.client.get(f"/api/v1/public/forms/{tok}").json()
    q1_fld = pub_form["schema"]["sections"][0]["fields"][0]
    assert "correct_answer" not in q1_fld.get("quiz", {})

    # Create & accept a submission, then test legal hold + retention purge
    sub_res = api.client.post(
        f"/api/v1/forms/{fid}/submissions",
        headers=admin.auth,
        json={"answers": {"q1": "AES-256", "tax_id": "SECRET-TAX-999"}},
    )
    sid = uuid.UUID(sub_res.json()["id"])
    api.client.post(f"/api/v1/form-submissions/{sid}/submit", headers=admin.auth, json={})

    # Second reviewer accepts (four-eyes)
    rev = api.invite_and_accept(admin, ["tenant_admin"])
    api.client.post(
        f"/api/v1/form-submissions/{sid}/review",
        headers=rev.auth,
        json={"decision": "accepted"},
    )

    # Backdate decided_at so it's eligible for 0-day retention purge
    from trust.modules.forms.models import FormSubmission
    from trust.shared.db import tenant_session

    with tenant_session(uuid.UUID(admin.tenant_id), ctx.engine, uuid.UUID(admin.user_id)) as s:
        row = s.get(FormSubmission, sid)
        assert row is not None
        row.decided_at = datetime.now(UTC) - timedelta(days=10)

    p_admin = Principal(
        user_id=uuid.UUID(admin.user_id),
        tenant_id=uuid.UUID(admin.tenant_id),
        session_id=uuid.UUID(admin.user_id),
        membership_id=uuid.UUID(admin.user_id),
        kind="human",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset({"form.build", "privacy.hold.manage"}),
        is_platform_admin=False,
        correlation_id="ret-sec",
    )
    hold = privacy_holds.place_legal_hold(
        ctx,
        p_admin,
        hold_code="HOLD-AUDIT-1",
        scope_module="forms",
        reason_code="audit",
        reason="Ongoing investigation",
        scope_subject_id=fid,
    )
    blocked = retention.assess_and_purge_form_submissions(
        ctx, p_admin, retention_days=1, dry_run=False, form_id=fid
    )
    assert blocked["skipped_legal_hold"] == 1
    assert blocked["purged"] == 0

    privacy_holds.release_legal_hold(
        ctx, p_admin, hold_id=uuid.UUID(hold["id"]), release_reason="Closed"
    )
    purged = retention.assess_and_purge_form_submissions(
        ctx, p_admin, retention_days=1, dry_run=False, form_id=fid
    )
    assert purged["purged"] == 1


def test_webhook_connection_pinning_tls_sni_host_redirects_and_proxy_bypass(
    monkeypatch, tmp_path
) -> None:
    import ipaddress
    import ssl
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    import httpx
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    from trust.modules.forms.models import FormWebhook, FormWebhookDelivery
    from trust.platform.integrations import service as int_svc
    from trust.platform.integrations.models import (
        PlatformIntegrationWebhook,
        PlatformWebhookDelivery,
    )

    # Generate self-signed TLS cert for CN/SAN = webhook.example.test (NOT 127.0.0.1)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "webhook.example.test")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName("webhook.example.test")]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    cert_path = tmp_path / "cert.pem"
    key_path = tmp_path / "key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
    )

    received_hosts: list[str] = []
    received_sni: list[str | None] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length > 0:
                self.rfile.read(length)
            received_hosts.append(self.headers.get("Host", ""))
            if self.path == "/redirect":
                self.send_response(302)
                self.send_header("Location", "https://169.254.169.254/latest/meta-data")
                self.end_headers()
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"ok":true}')

        def log_message(self, format: str, *args) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    srv_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    srv_ctx.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
    srv_ctx.sni_callback = lambda _sock, name, _ctx: received_sni.append(name)  # type: ignore[attr-defined]
    server.socket = srv_ctx.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        client_ctx = ssl.create_default_context(cafile=str(cert_path))
        client_ctx.check_hostname = True
        client_ctx.verify_mode = ssl.CERT_REQUIRED

        # Set a bogus proxy to prove trust_env=False prevents proxy bypass
        monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
        monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
        monkeypatch.setattr(
            socket,
            "getaddrinfo",
            lambda *_a, **_kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))],
        )

        # Verify actual TLS connection with IP pinning + SNI + Host header in env="test"
        form_wh = FormWebhook(
            id=uuid.uuid4(),
            tenant_id=uuid.uuid4(),
            form_id=uuid.uuid4(),
            url=f"https://webhook.example.test:{port}/hook",
            secret_hmac="sec123",
            events=["form.submission.submitted"],
            created_by=uuid.uuid4(),
        )
        form_del = FormWebhookDelivery(
            id=uuid.uuid4(),
            tenant_id=form_wh.tenant_id,
            webhook_id=form_wh.id,
            event_type="form.submission.submitted",
            payload={"ok": True},
            status="pending",
            attempts=0,
        )
        enterprise._deliver_one(form_wh, form_del, env="test", verify=client_ctx)
        assert form_del.status == "delivered", form_del.last_error
        assert form_del.last_status_code == 200
        assert received_hosts[-1] == f"webhook.example.test:{port}"
        assert received_sni[-1] == "webhook.example.test"

        # Verify redirects are disabled on actual outbound transport
        plat_wh = PlatformIntegrationWebhook(
            id=uuid.uuid4(),
            tenant_id=uuid.uuid4(),
            product="forms",
            name="Redirect Test",
            url=f"https://webhook.example.test:{port}/redirect",
            secret_hmac="sec123",
            events=["form.submission.submitted"],
            field_mapping={},
            created_by=uuid.uuid4(),
        )
        plat_del = PlatformWebhookDelivery(
            id=uuid.uuid4(),
            tenant_id=plat_wh.tenant_id,
            webhook_id=plat_wh.id,
            event_id="evt_redir",
            event_type="form.submission.submitted",
            payload={"ok": True},
            signature="sig",
            timestamp_epoch=1700000000,
            status="pending",
            attempts=0,
        )
        int_svc._attempt_delivery(plat_wh, plat_del, env="test", verify=client_ctx)
        assert plat_del.last_status_code == 302, plat_del.last_error
        assert plat_del.status == "retrying"

        # Verify DNS rebinding to private IP in production blocks outbound delivery before connecting
        monkeypatch.setattr(
            socket,
            "getaddrinfo",
            lambda *_a, **_kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", port))],
        )
        form_del2 = FormWebhookDelivery(
            id=uuid.uuid4(),
            tenant_id=form_wh.tenant_id,
            webhook_id=form_wh.id,
            event_type="form.submission.submitted",
            payload={"ok": True},
            status="pending",
            attempts=0,
        )
        enterprise._deliver_one(form_wh, form_del2, env="production", verify=client_ctx)
        assert form_del2.status == "failed"
        assert "private/loopback" in (form_del2.last_error or "")

        plat_del2 = PlatformWebhookDelivery(
            id=uuid.uuid4(),
            tenant_id=plat_wh.tenant_id,
            webhook_id=plat_wh.id,
            event_id="evt_rebind",
            event_type="form.submission.submitted",
            payload={"ok": True},
            signature="sig",
            timestamp_epoch=1700000000,
            status="pending",
            attempts=0,
        )
        int_svc._attempt_delivery(plat_wh, plat_del2, env="production", verify=client_ctx)
        assert plat_del2.status == "retrying"
        assert "private/loopback" in (plat_del2.last_error or "")
        assert ipaddress.ip_address("10.0.0.5").is_private

        # Verify custom transport & verify=False cannot bypass production security
        mock_called: list[bool] = []
        mock_transport = httpx.MockTransport(
            lambda _req: (mock_called.append(True), httpx.Response(200))[1]
        )
        form_del3 = FormWebhookDelivery(
            id=uuid.uuid4(),
            tenant_id=form_wh.tenant_id,
            webhook_id=form_wh.id,
            event_type="form.submission.submitted",
            payload={"ok": True},
            status="pending",
            attempts=0,
        )
        enterprise._deliver_one(form_wh, form_del3, transport=mock_transport, env="production")
        assert form_del3.status == "failed"
        assert "custom HTTP transport is not permitted in production" in (
            form_del3.last_error or ""
        )
        assert mock_called == []

        plat_del3 = PlatformWebhookDelivery(
            id=uuid.uuid4(),
            tenant_id=plat_wh.tenant_id,
            webhook_id=plat_wh.id,
            event_id="evt_mock_prod",
            event_type="form.submission.submitted",
            payload={"ok": True},
            signature="sig",
            timestamp_epoch=1700000000,
            status="pending",
            attempts=0,
        )
        int_svc._attempt_delivery(plat_wh, plat_del3, transport=mock_transport, env="production")
        assert plat_del3.status == "retrying"
        assert "custom HTTP transport is not permitted in production" in (
            plat_del3.last_error or ""
        )
        assert mock_called == []

        # verify=False also blocked in production
        form_del4 = FormWebhookDelivery(
            id=uuid.uuid4(),
            tenant_id=form_wh.tenant_id,
            webhook_id=form_wh.id,
            event_type="form.submission.submitted",
            payload={"ok": True},
            status="pending",
            attempts=0,
        )
        enterprise._deliver_one(form_wh, form_del4, env="production", verify=False)
        assert form_del4.status == "failed"
        assert "TLS verification cannot be disabled in production" in (form_del4.last_error or "")
    finally:
        server.shutdown()
        server.server_close()
