"""Integration tests for Forms Enterprise vertical slice: expanded fields, public links/QR, search/sort/assign, CSV/PDF exports, Rooman Mail, signed webhooks, and multi-level approvals."""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import uuid

import httpx
import pytest
from pypdf import PdfReader
from tests.integration.conftest import Api

from trust.modules.forms.enterprise import (
    dispatch_form_webhooks,
    retry_webhook_delivery,
)

pytestmark = pytest.mark.integration


def test_forms_enterprise_public_exports_mail_webhooks_and_approvals(api: Api) -> None:
    admin = api.signup("Forms Enterprise Org")
    reviewer2 = api.invite_and_accept(admin, ["procurement_manager"])
    delegate = api.invite_and_accept(admin, ["procurement_manager"])

    schema = {
        "sections": [
            {
                "key": "page1",
                "title": "Contact & Order",
                "fields": [
                    {"key": "h1", "label": "Contact Info", "type": "heading"},
                    {"key": "phone_no", "label": "Phone", "type": "phone", "required": True},
                    {"key": "website", "label": "Website", "type": "url", "required": False},
                    {"key": "pref_time", "label": "Time", "type": "time", "required": False},
                    {"key": "rating_val", "label": "Rating", "type": "rating", "required": True},
                    {
                        "key": "tier",
                        "label": "Tier",
                        "type": "radio",
                        "required": True,
                        "constraints": {"options": ["Standard", "Enterprise"]},
                    },
                    {"key": "qty", "label": "Qty", "type": "number", "required": True},
                    {"key": "unit_price", "label": "Price", "type": "number", "required": True},
                    {
                        "key": "total_cost",
                        "label": "Total",
                        "type": "formula",
                        "formula_expr": "qty * unit_price",
                    },
                    {"key": "pb1", "label": "Break", "type": "page_break"},
                    {"key": "sig", "label": "Signature", "type": "signature", "required": True},
                ],
            }
        ]
    }

    create_resp = api.client.post(
        "/api/v1/forms",
        headers=admin.auth,
        json={
            "key": "ent-intake",
            "title": "Enterprise Intake",
            "audience": "both",
            "schema": schema,
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    form_id = create_resp.json()["id"]

    # Configure Rooman Mail notifications and 2-stage sequential approval
    upd = api.client.patch(
        f"/api/v1/forms/{form_id}",
        headers=admin.auth,
        json={
            "settings": {
                "notify_emails": ["intake-alerts@rooman.net"],
                "respondent_confirmation_enabled": True,
                "thank_you_message": "Received by Rooman Enterprise Forms.",
                "approval_stages": [
                    {"stage_name": "L1 Triage", "required_role": "procurement_manager"},
                    {"stage_name": "L2 Final", "required_role": "procurement_manager"},
                ],
            }
        },
    )
    assert upd.status_code == 200, upd.text
    assert (
        api.client.post(f"/api/v1/forms/{form_id}/publish", headers=admin.auth).status_code == 200
    )

    # Enable public link, QR SVG & embed code
    pub_resp = api.client.post(
        f"/api/v1/forms/{form_id}/public-link",
        headers=admin.auth,
        json={"embed_enabled": True},
    )
    assert pub_resp.status_code == 200, pub_resp.text
    pub_data = pub_resp.json()
    token = pub_data["public_token"]
    assert "<svg" in pub_data["qr_svg"]
    assert "<iframe" in pub_data["iframe_html"]

    # Anonymous GET & POST public form
    get_pub = api.client.get(f"/api/v1/public/forms/{token}")
    assert get_pub.status_code == 200
    assert get_pub.json()["title"] == "Enterprise Intake"

    sub_pub = api.client.post(
        f"/api/v1/public/forms/{token}/submissions",
        json={
            "respondent_email": "guest@example.com",
            "answers": {
                "phone_no": "+91 9876543210",
                "website": "https://rooman.net",
                "pref_time": "14:30",
                "rating_val": 5,
                "tier": "Enterprise",
                "qty": 3,
                "unit_price": 250,
                "sig": "Guest Signer",
            },
        },
    )
    assert sub_pub.status_code == 201, sub_pub.text
    sub_id = sub_pub.json()["submission_id"]
    assert sub_pub.json()["thank_you_message"] == "Received by Rooman Enterprise Forms."

    # Verify Rooman Mail sent both internal alert and respondent confirmation
    recent_tos = [m.to for m in api.mailer.sent[-2:]]
    assert "intake-alerts@rooman.net" in recent_tos
    assert "guest@example.com" in recent_tos

    # Verify formula computed + search/sort/CSV/PDF/assign/comments
    inbox = api.client.get(
        "/api/v1/form-submissions",
        headers=admin.auth,
        params={"q": "Enterprise", "sort_by": "submitted_at", "sort_dir": "desc"},
    )
    assert inbox.status_code == 200
    items = inbox.json()["items"]
    assert len(items) == 1
    assert items[0]["answers"]["total_cost"] == 750.0
    assert items[0]["is_anonymous"] is True

    csv_resp = api.client.get("/api/v1/form-submissions/export.csv", headers=admin.auth)
    assert csv_resp.status_code == 200
    assert "guest@example.com" in csv_resp.text

    pdf_resp = api.client.get(f"/api/v1/form-submissions/{sub_id}/export.pdf", headers=admin.auth)
    assert pdf_resp.status_code == 200
    assert len(PdfReader(io.BytesIO(pdf_resp.content)).pages) == 1

    # Assign & comment
    assert (
        api.client.post(
            f"/api/v1/form-submissions/{sub_id}/assign",
            headers=admin.auth,
            json={"assignee_id": reviewer2.user_id},
        ).status_code
        == 200
    )
    assert (
        api.client.post(
            f"/api/v1/form-submissions/{sub_id}/comments",
            headers=admin.auth,
            json={"body": "Looks complete, forwarding to L1/L2."},
        ).status_code
        == 201
    )

    # Multi-level sequential approval + delegation
    assert (
        api.client.post(
            f"/api/v1/form-submissions/{sub_id}/approvals/2/delegate",
            headers=admin.auth,
            json={"to_user_id": delegate.user_id},
        ).status_code
        == 200
    )
    r1 = api.client.post(
        f"/api/v1/form-submissions/{sub_id}/review",
        headers=reviewer2.auth,
        json={"decision": "accepted", "reason": "L1 ok"},
    )
    assert r1.status_code == 200 and r1.json()["status"] == "submitted"

    # Non-delegate cannot approve delegated Stage 2
    assert (
        api.client.post(
            f"/api/v1/form-submissions/{sub_id}/review",
            headers=reviewer2.auth,
            json={"decision": "accepted"},
        ).status_code
        == 403
    )
    r2 = api.client.post(
        f"/api/v1/form-submissions/{sub_id}/review",
        headers=delegate.auth,
        json={"decision": "accepted", "reason": "L2 ok"},
    )
    assert r2.status_code == 200 and r2.json()["status"] == "accepted"

    # Signed webhooks: create, fail on 503, inspect deliveries, and retry to 200
    wh_resp = api.client.post(
        f"/api/v1/forms/{form_id}/webhooks",
        headers=admin.auth,
        json={"url": "https://hooks.rooman.example/forms"},
    )
    assert wh_resp.status_code == 201
    secret = wh_resp.json()["secret_hmac"]

    ctx = api.client.app.state.ctx
    tid = uuid.UUID(admin.tenant_id)
    captured_sigs: list[tuple[str, bytes]] = []

    def fail_transport(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="upstream down")

    def ok_transport(req: httpx.Request) -> httpx.Response:
        captured_sigs.append((req.headers["X-Trust-Signature"], req.content))
        return httpx.Response(200, json={"ok": True})

    sent = dispatch_form_webhooks(
        ctx,
        tenant_id=tid,
        form_id=uuid.UUID(form_id),
        submission_id=uuid.UUID(sub_id),
        event_type="form.submission.submitted",
        payload={"submission_id": sub_id},
        transport=httpx.MockTransport(fail_transport),
    )
    assert sent == 1
    deliveries = api.client.get(
        f"/api/v1/forms/{form_id}/webhook-deliveries", headers=admin.auth
    ).json()["items"]
    assert len(deliveries) == 1
    assert deliveries[0]["status"] == "failed"

    # Retry with healthy transport
    from trust.platform.authorization.policy import Principal

    p_admin = Principal(
        user_id=uuid.UUID(admin.user_id),
        tenant_id=tid,
        session_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind="human",
        user_kind="internal",
        vendor_id=None,
        is_platform_admin=False,
        permissions=frozenset({"form.build"}),
        correlation_id="wh-retry",
    )
    retried = retry_webhook_delivery(
        ctx,
        p_admin,
        uuid.UUID(deliveries[0]["id"]),
        transport=httpx.MockTransport(ok_transport),
    )
    assert retried["status"] == "delivered"
    assert retried["attempts"] == 2
    sig_hdr, raw_body = captured_sigs[0]
    expected = "v1=" + hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    assert hmac.compare_digest(sig_hdr, expected)
    assert json.loads(raw_body.decode("utf-8"))["event_type"] == "form.submission.submitted"
