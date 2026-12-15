"""Integration, security, and tenant-isolation tests for Forms Slice 3."""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from datetime import timedelta

import pytest
from sqlalchemy.orm import Session

from trust.modules.forms import payments, portal, prefill, service, submissions
from trust.modules.forms.models import FormSubmission
from trust.modules.forms.quizzes import strip_quiz_secrets
from trust.platform.authorization.policy import Principal
from trust.platform.integrations import service as int_svc
from trust.shared.db import tenant_session
from trust.shared.errors import (
    Conflict,
    Forbidden,
    NotFound,
    Unauthenticated,
    ValidationFailed,
)


def _principal(tenant_id: uuid.UUID, user_id: uuid.UUID, perms: set[str]) -> Principal:
    return Principal(
        user_id=user_id,
        tenant_id=tenant_id,
        session_id=user_id,
        membership_id=user_id,
        kind="human",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset(perms),
        is_platform_admin=False,
        correlation_id=f"test-{user_id.hex[:8]}",
    )


def _seed_quiz_and_order_form(ctx, p: Principal, *, timer_mins: int | None = None) -> dict:
    schema = {
        "sections": [
            {
                "key": "sec_1",
                "title": "Assessment & Order",
                "fields": [
                    {
                        "key": "q1",
                        "label": "Capital of India",
                        "type": "select",
                        "required": True,
                        "constraints": {"options": ["New Delhi", "Mumbai"]},
                        "quiz": {"points": 10, "correct_answer": "New Delhi"},
                    },
                    {
                        "key": "notes",
                        "label": "Notes",
                        "type": "text",
                        "required": False,
                    },
                ],
            }
        ]
    }
    settings = {
        "quiz": {
            "enabled": True,
            "pass_threshold_percent": 70,
            "max_attempts": 1,
            "show_results_to_respondent": True,
        },
        "i18n": {
            "default_language": "en",
            "supported_languages": ["en", "ar"],
            "rtl_languages": ["ar"],
        },
    }
    if timer_mins is not None:
        settings["timer"] = {"enabled": True, "time_limit_minutes": timer_mins}

    created = service.create_form(
        ctx,
        p,
        key=f"slice3_{uuid.uuid4().hex[:8]}",
        title="Slice 3 Form",
        audience="both",
        schema=schema,
    )
    fid = uuid.UUID(created["id"])
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        from trust.modules.forms.models import Form

        f_row = s.get(Form, fid)
        assert f_row is not None
        f_row.settings = settings
    service.publish_form(ctx, p, fid)
    return created


def test_payments_lifecycle_idempotency_and_webhook_verification(api, databases) -> None:
    ctx = api.client.app.state.ctx
    t1, u1 = uuid.uuid4(), uuid.uuid4()
    t2, u2 = uuid.uuid4(), uuid.uuid4()
    # Ensure tenants exist in DB via service helpers or direct tenant creation
    from trust.platform.tenancy.models import Tenant

    with Session(databases.owner) as s, s.begin():
        s.add_all(
            [
                Tenant(id=t1, name="Pay Org 1", slug=f"pay1-{t1.hex[:6]}"),
                Tenant(id=t2, name="Pay Org 2", slug=f"pay2-{t2.hex[:6]}"),
            ]
        )

    p1 = _principal(t1, u1, {"form.build", "form.read", "form.submit", "form.review"})
    p2 = _principal(t2, u2, {"form.build", "form.read", "form.submit", "form.review"})
    form = _seed_quiz_and_order_form(ctx, p1)
    fid = uuid.UUID(form["id"])

    # Live provider without credentials must fail honestly
    with pytest.raises(ValidationFailed, match="not configured"):
        payments.create_order(
            ctx,
            p1,
            fid,
            line_items=[
                {"sku": "kit", "name": "Starter Kit", "quantity": 1, "unit_amount_minor": 5000}
            ],
            provider="stripe",
        )

    # Create order with idempotency key using mock_local
    o1 = payments.create_order(
        ctx,
        p1,
        fid,
        line_items=[
            {"sku": "kit", "name": "Starter Kit", "quantity": 2, "unit_amount_minor": 2500}
        ],
        currency="INR",
        provider="mock_local",
        idempotency_key="idem-key-1",
    )
    assert o1["amount_minor"] == 5000
    assert o1["simulated"] is True
    o1_dup = payments.create_order(
        ctx,
        p1,
        fid,
        line_items=[
            {"sku": "kit", "name": "Starter Kit", "quantity": 2, "unit_amount_minor": 2500}
        ],
        idempotency_key="idem-key-1",
    )
    assert o1_dup["id"] == o1["id"]

    # Cross-tenant isolation
    with pytest.raises(NotFound):
        payments.get_order(ctx, p2, uuid.UUID(o1["id"]))

    # Signed webhook verification + duplicate event idempotency
    body = json.dumps(
        {
            "tenant_id": str(t1),
            "order_id": o1["id"],
            "provider_event_id": "evt_pay_1",
            "status": "paid",
        }
    ).encode("utf-8")
    with pytest.raises(Unauthenticated):
        payments.handle_payment_webhook(ctx, "mock_local", body, "bad-sig")

    sig = hmac.new(b"rooman-mock-payment-dev-secret", body, hashlib.sha256).hexdigest()
    res1 = payments.handle_payment_webhook(ctx, "mock_local", body, sig)
    assert res1["duplicate"] is False
    assert res1["order"]["status"] == "paid"
    assert res1["order"]["receipt_number"].startswith("RCPT-")

    res2 = payments.handle_payment_webhook(ctx, "mock_local", body, sig)
    assert res2["duplicate"] is True

    reconciled = payments.reconcile_order(ctx, p1, uuid.UUID(o1["id"]))
    assert reconciled["status"] == "paid"


def test_integrations_api_keys_and_signed_webhooks(api, databases) -> None:
    ctx = api.client.app.state.ctx
    t1, u1 = uuid.uuid4(), uuid.uuid4()
    t2, u2 = uuid.uuid4(), uuid.uuid4()
    from trust.platform.tenancy.models import Tenant

    with Session(databases.owner) as s, s.begin():
        s.add_all(
            [
                Tenant(id=t1, name="Int Org 1", slug=f"int1-{t1.hex[:6]}"),
                Tenant(id=t2, name="Int Org 2", slug=f"int2-{t2.hex[:6]}"),
            ]
        )

    p1 = _principal(t1, u1, {"form.build", "form.read", "form.submit"})
    p2 = _principal(t2, u2, {"form.build", "form.read", "form.submit"})

    key_out = int_svc.create_api_key(ctx, p1, name="CI Key", scopes=["forms.read"])
    raw_key = key_out["api_key"]
    assert raw_key.startswith("rtk_")

    tid, _ = int_svc.authenticate_api_key(ctx, raw_key, "forms.read")
    assert tid == t1
    with pytest.raises(Forbidden):
        int_svc.authenticate_api_key(ctx, raw_key, "submissions.write")

    # Cross-tenant revoke denied
    with pytest.raises(NotFound):
        int_svc.revoke_api_key(ctx, p2, uuid.UUID(key_out["id"]))

    int_svc.revoke_api_key(ctx, p1, uuid.UUID(key_out["id"]))
    with pytest.raises(Unauthenticated):
        int_svc.authenticate_api_key(ctx, raw_key, "forms.read")

    # Signed webhook verification + replay protection + field mapping
    secret = "wh-secret-test"
    payload = {"submission": {"id": "s-1", "total": 100}}
    mapped = int_svc.apply_field_mapping(payload, {"sub_id": "submission.id"})
    assert mapped == {"sub_id": "s-1"}
    sig = int_svc.sign_webhook_payload(secret, 1_700_000_000, "evt_1", mapped)
    assert int_svc.verify_signed_webhook(
        secret, 1_700_000_000, "evt_1", mapped, sig, now_epoch=1_700_000_050
    )
    assert not int_svc.verify_signed_webhook(
        secret, 1_700_000_000, "evt_1", mapped, sig, now_epoch=1_700_001_000
    )


def test_quizzes_timers_prefill_and_portal_verification(api, databases) -> None:
    ctx = api.client.app.state.ctx
    t1, u1 = uuid.uuid4(), uuid.uuid4()
    from trust.platform.tenancy.models import Tenant

    with Session(databases.owner) as s, s.begin():
        s.add(Tenant(id=t1, name="Quiz Org", slug=f"quiz-{t1.hex[:6]}"))

    p1 = _principal(t1, u1, {"form.build", "form.read", "form.submit", "form.review"})
    form = _seed_quiz_and_order_form(ctx, p1, timer_mins=15)
    fid = uuid.UUID(form["id"])

    # Answer keys stripped for respondents
    stripped = strip_quiz_secrets(form["versions"][0]["schema"])
    q1_field = stripped["sections"][0]["fields"][0]
    assert "correct_answer" not in q1_field["quiz"]

    # Client-submission idempotency & server-side timer
    sub1 = submissions.create_submission(ctx, p1, fid, client_submission_id="offline-uuid-1")
    sub1_dup = submissions.create_submission(ctx, p1, fid, client_submission_id="offline-uuid-1")
    assert sub1["id"] == sub1_dup["id"]
    assert sub1["expires_at"] is not None

    submitted = submissions.submit_submission(
        ctx, p1, uuid.UUID(sub1["id"]), answers={"q1": "New Delhi"}
    )
    assert submitted["quiz_result"]["passed"] is True
    assert submitted["quiz_result"]["percentage"] == 100.0
    assert "grading_breakdown" not in submitted["quiz_result"]

    # Second attempt exceeds max_attempts = 1
    sub2 = submissions.create_submission(ctx, p1, fid)
    with pytest.raises(Conflict, match="maximum attempts"):
        submissions.submit_submission(ctx, p1, uuid.UUID(sub2["id"]), answers={"q1": "Mumbai"})

    # Expired timer rejected server-side
    sub3 = submissions.create_submission(ctx, p1, fid)
    with tenant_session(t1, ctx.engine, u1) as s:
        row = s.get(FormSubmission, uuid.UUID(sub3["id"]))
        assert row is not None
        row.expires_at = row.started_at - timedelta(seconds=10)
    with pytest.raises(Conflict, match="expired"):
        submissions.submit_submission(ctx, p1, uuid.UUID(sub3["id"]), answers={"q1": "New Delhi"})

    # Signed prefill token
    ptok = prefill.sign_prefill_token(t1, fid, {"notes": "Prefilled safely"})
    assert prefill.verify_prefill_token(ptok, expected_form_id=fid) == {"notes": "Prefilled safely"}

    # Portal config & honest DNS verification
    cfg = portal.upsert_portal_config(
        ctx,
        p1,
        portal_slug=f"portal-{t1.hex[:6]}",
        brand_name="Rooman Portal",
        custom_domain="forms.example.com",
        published=True,
    )
    assert cfg["dns_verified"] is False
    assert cfg["tls_status"] == "pending_dns"

    unmatched = portal.verify_portal_domain(ctx, p1, txt_resolver=lambda _d: [])
    assert unmatched["dns_verified"] is False
    assert unmatched["tls_status"] == "pending_dns"

    matched = portal.verify_portal_domain(
        ctx,
        p1,
        txt_resolver=lambda _d: [f"rooman-verify={cfg['verification_token']}"],
    )
    assert matched["dns_verified"] is True
    assert matched["tls_status"] == "dns_verified_tls_pending"
