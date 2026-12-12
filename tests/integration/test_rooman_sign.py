"""Integration tests for Rooman Sign shared service (RLS, sequential/parallel OTP signing, PDF & audit)."""

from __future__ import annotations

import io
import re
import uuid

import pytest
from pypdf import PdfReader
from sqlalchemy import select
from trust.modules.contracts.events import SIGN_CONSUMER_NAME, handle_sign_event
from trust.modules.contracts.models import Contract, SignatureRequest
from trust.platform.audit.models import AuditEvent
from trust.platform.sign.models import SignAuditEvent, SignEnvelope, SignSigner
from trust.platform.sign.service import verify_signer_otp
from trust.shared.db import tenant_session
from trust.shared.errors import ValidationFailed
from trust.shared.outbox import EventEnvelope, consume_idempotent

from tests.integration.conftest import Api
from tests.integration.test_contracts import _onboard_active_vendor

pytestmark = pytest.mark.integration


def test_rooman_sign_sequential_workflow_and_tenant_isolation(api: Api) -> None:
    admin = api.signup("Rooman Sign Co")
    other = api.signup("Other Sign Co")

    create_resp = api.client.post(
        "/api/v1/sign/envelopes",
        headers=admin.auth,
        json={
            "title": "Master Services Agreement",
            "source_module": "contracts",
            "signing_order": "sequential",
            "signers": [
                {"name": "Signer One", "email": "s1@rooman.net", "routing_order": 1},
                {"name": "Signer Two", "email": "s2@rooman.net", "routing_order": 2},
            ],
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    env = create_resp.json()
    env_id = env["id"]
    assert env["signature_assurance_level"] == "simple_electronic_signature"
    tok1 = env["signer_tokens"]["s1@rooman.net"]
    tok2 = env["signer_tokens"]["s2@rooman.net"]

    # Cross-tenant isolation: other tenant cannot read or verify admin's envelope
    assert (
        api.client.get(f"/api/v1/sign/envelopes/{env_id}", headers=other.auth).status_code == 404
    )

    # Sequential enforcement: Signer Two cannot sign before Signer One
    s2_session = api.client.get(f"/api/v1/sign/sessions/{tok2}").json()
    assert s2_session["is_turn"] is False

    # Signer One: OTP -> verify -> typed signature
    assert api.client.post(f"/api/v1/sign/sessions/{tok1}/otp").status_code == 200
    otp1_match = re.search(r"code is:\s*(\d{6})", api.mailer.sent[-1].body)
    assert otp1_match is not None
    assert (
        api.client.post(
            f"/api/v1/sign/sessions/{tok1}/otp/verify",
            json={"otp_code": otp1_match.group(1)},
        ).status_code
        == 200
    )
    sub1 = api.client.post(
        f"/api/v1/sign/sessions/{tok1}/submit",
        json={
            "signature_type": "typed",
            "signature_value": "Signer One",
            "consent_accepted": True,
        },
    )
    assert sub1.status_code == 200, sub1.text
    assert sub1.json()["envelope_status"] == "in_progress"

    # Signer Two: now it's their turn; OTP -> verify -> drawn signature
    s2_session_now = api.client.get(f"/api/v1/sign/sessions/{tok2}").json()
    assert s2_session_now["is_turn"] is True
    assert api.client.post(f"/api/v1/sign/sessions/{tok2}/otp").status_code == 200
    otp2_match = re.search(r"code is:\s*(\d{6})", api.mailer.sent[-1].body)
    assert otp2_match is not None
    assert (
        api.client.post(
            f"/api/v1/sign/sessions/{tok2}/otp/verify",
            json={"otp_code": otp2_match.group(1)},
        ).status_code
        == 200
    )
    sub2 = api.client.post(
        f"/api/v1/sign/sessions/{tok2}/submit",
        json={
            "signature_type": "drawn",
            "signature_value": "data:image/png;base64,iVBORw0KGgo=",
            "consent_accepted": True,
        },
    )
    assert sub2.status_code == 200, sub2.text
    assert sub2.json()["envelope_status"] == "completed"
    assert sub2.json()["signed_document_sha256"]

    # Verify audit chain, signed PDF, and evidence report
    verify_resp = api.client.get(f"/api/v1/sign/envelopes/{env_id}/verify", headers=admin.auth)
    assert verify_resp.status_code == 200
    vbody = verify_resp.json()
    assert vbody["verified"] is True
    assert vbody["audit_chain"]["valid"] is True
    assert vbody["signed_pdf_integrity_ok"] is True

    pdf_resp = api.client.get(f"/api/v1/sign/envelopes/{env_id}/signed-pdf", headers=admin.auth)
    assert pdf_resp.status_code == 200
    assert len(PdfReader(io.BytesIO(pdf_resp.content)).pages) >= 1

    ev_resp = api.client.get(f"/api/v1/sign/envelopes/{env_id}/evidence", headers=admin.auth)
    assert ev_resp.status_code == 200
    assert ev_resp.json()["signature_assurance_level"] == "simple_electronic_signature"


def test_rooman_sign_otp_single_use_and_attempt_lockout(api: Api) -> None:
    admin = api.signup("Rooman Sign OTP Org")
    create_resp = api.client.post(
        "/api/v1/sign/envelopes",
        headers=admin.auth,
        json={
            "title": "NDA",
            "signers": [{"name": "Alice", "email": "alice@rooman.net"}],
        },
    )
    assert create_resp.status_code == 201
    tok = create_resp.json()["signer_tokens"]["alice@rooman.net"]

    assert api.client.post(f"/api/v1/sign/sessions/{tok}/otp").status_code == 200
    otp_match = re.search(r"code is:\s*(\d{6})", api.mailer.sent[-1].body)
    assert otp_match is not None
    code = otp_match.group(1)

    # Verify once -> succeeds; replay same OTP -> rejected (single-use)
    assert (
        api.client.post(
            f"/api/v1/sign/sessions/{tok}/otp/verify", json={"otp_code": code}
        ).status_code
        == 200
    )
    assert (
        api.client.post(
            f"/api/v1/sign/sessions/{tok}/otp/verify", json={"otp_code": code}
        ).status_code
        == 422
    )

    # New envelope to test 5-attempt lockout & resend block
    create2 = api.client.post(
        "/api/v1/sign/envelopes",
        headers=admin.auth,
        json={
            "title": "NDA 2",
            "signers": [{"name": "Bob", "email": "bob@rooman.net"}],
        },
    )
    tok2 = create2.json()["signer_tokens"]["bob@rooman.net"]
    assert api.client.post(f"/api/v1/sign/sessions/{tok2}/otp").status_code == 200
    for _ in range(5):
        r = api.client.post(
            f"/api/v1/sign/sessions/{tok2}/otp/verify", json={"otp_code": "000000"}
        )
        assert r.status_code == 422
    assert (
        api.client.post(
            f"/api/v1/sign/sessions/{tok2}/otp/verify", json={"otp_code": "000000"}
        ).status_code
        == 403
    )
    # Resending OTP after lockout must also be blocked
    assert api.client.post(f"/api/v1/sign/sessions/{tok2}/otp").status_code == 403


def test_rooman_sign_contract_completion_sync_idempotency_and_retry(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = api.client.app.state.ctx
    monkeypatch.setattr(ctx.settings, "signature_provider", "rooman_sign")

    admin = api.signup("Rooman Sign Sync Org")
    approver = api.invite_and_accept(admin, ["contract_approver"])
    vid, _ = _onboard_active_vendor(api, admin, "Sync Vendor")

    c_resp = api.client.post(
        "/api/v1/contracts",
        headers=admin.auth,
        json={
            "vendor_id": vid,
            "title": "Sync MSA",
            "contract_type": "msa",
            "body_text": "Confidentiality, termination, liability cap, payment terms, governing law.",
            "value_amount": 10000,
            "start_on": "2026-01-01",
            "end_on": "2027-01-01",
        },
    )
    assert c_resp.status_code == 201, c_resp.text
    cid = c_resp.json()["id"]

    assert (
        api.client.post(
            f"/api/v1/contracts/{cid}/actions/submit-review", headers=admin.auth, json={}
        ).status_code
        == 200
    )
    assert (
        api.client.post(
            f"/api/v1/contracts/{cid}/actions/submit-approval",
            headers=admin.auth,
            json={"stages": [{"stage_name": "Legal", "required_role": "contract_approver"}]},
        ).status_code
        == 200
    )
    assert (
        api.client.post(
            f"/api/v1/contracts/{cid}/approve",
            headers=approver.auth,
            json={"decision": "approve"},
        ).status_code
        == 200
    )

    sig_resp = api.client.post(
        f"/api/v1/contracts/{cid}/send-for-signature",
        headers=admin.auth,
        json={
            "signers": [{"name": "Vendor Signer", "email": "vs@rooman.net", "role": "Vendor"}]
        },
    )
    assert sig_resp.status_code == 200, sig_resp.text
    assert sig_resp.json()["provider"] == "rooman_sign"
    env_id = sig_resp.json()["provider_envelope_id"]

    # Retrieve signer link token from Rooman Sign invite mail
    invite_mail = next(
        m for m in reversed(api.mailer.sent) if m.to == "vs@rooman.net" and "/sign/" in m.body
    )
    tok_match = re.search(r"/sign/([^\s]+)", invite_mail.body)
    assert tok_match is not None
    tok = tok_match.group(1)

    assert api.client.post(f"/api/v1/sign/sessions/{tok}/otp").status_code == 200
    otp_match = re.search(r"code is:\s*(\d{6})", api.mailer.sent[-1].body)
    assert otp_match is not None
    assert (
        api.client.post(
            f"/api/v1/sign/sessions/{tok}/otp/verify", json={"otp_code": otp_match.group(1)}
        ).status_code
        == 200
    )

    # Simulate transient outbox dispatch failure on submit -> outbox row stays queued for retry
    orig_dispatch = ctx.dispatch_outbox
    monkeypatch.setattr(
        ctx, "dispatch_outbox", lambda _tid: (_ for _ in ()).throw(RuntimeError("transient"))
    )
    sub_resp = api.client.post(
        f"/api/v1/sign/sessions/{tok}/submit",
        json={
            "signature_type": "typed",
            "signature_value": "Vendor Signer",
            "consent_accepted": True,
        },
    )
    assert sub_resp.status_code == 200, sub_resp.text
    assert sub_resp.json()["envelope_status"] == "completed"
    assert (
        api.client.get(f"/api/v1/contracts/{cid}", headers=admin.auth).json()["status"]
        == "out_for_signature"
    )

    # Retry outbox dispatch -> Contract transitions to executed
    monkeypatch.setattr(ctx, "dispatch_outbox", orig_dispatch)
    processed = ctx.dispatch_outbox(uuid.UUID(admin.tenant_id))
    assert processed >= 1
    assert (
        api.client.get(f"/api/v1/contracts/{cid}", headers=admin.auth).json()["status"]
        == "executed"
    )

    # Wrong-tenant event and duplicate replay must not create duplicate execution audit records
    tid = uuid.UUID(admin.tenant_id)
    with tenant_session(tid, ctx.engine, None) as s:
        req = s.execute(
            select(SignatureRequest).where(SignatureRequest.contract_id == uuid.UUID(cid))
        ).scalar_one()
        assert req.status == "completed"
        wrong_ev = EventEnvelope(
            event_id=uuid.uuid4(),
            type="sign.envelope.completed",
            schema_version=1,
            tenant_id=uuid.uuid4(),
            payload={
                "envelope_id": env_id,
                "source_module": "contracts",
                "source_entity_id": cid,
            },
            correlation_id="wrong-tenant",
        )
        handle_sign_event(s, wrong_ev)

        dup_ev = EventEnvelope(
            event_id=uuid.uuid4(),
            type="sign.envelope.completed",
            schema_version=1,
            tenant_id=tid,
            payload={
                "envelope_id": env_id,
                "source_module": "contracts",
                "source_entity_id": cid,
            },
            correlation_id="dup-replay",
        )
        assert consume_idempotent(s, SIGN_CONSUMER_NAME, dup_ev, handle_sign_event) is True
        assert consume_idempotent(s, SIGN_CONSUMER_NAME, dup_ev, handle_sign_event) is False

        exec_audits = list(
            s.execute(
                select(AuditEvent).where(
                    AuditEvent.resource_id == uuid.UUID(cid),
                    AuditEvent.action == "contract.executed",
                )
            ).scalars()
        )
        assert len(exec_audits) == 1
        c_row = s.get(Contract, uuid.UUID(cid))
        assert c_row is not None and c_row.status == "executed"


def test_verify_signer_otp_transaction_boundary_isolation(api: Api, databases) -> None:  # type: ignore[no-untyped-def]
    ctx = api.client.app.state.ctx
    admin = api.signup("OTP Tx Boundary Org")
    create_resp = api.client.post(
        "/api/v1/sign/envelopes",
        headers=admin.auth,
        json={"title": "Tx Boundary NDA", "signers": [{"name": "Eve", "email": "eve@rooman.net"}]},
    )
    assert create_resp.status_code == 201
    env_id = uuid.UUID(create_resp.json()["id"])
    tok = create_resp.json()["signer_tokens"]["eve@rooman.net"]
    assert api.client.post(f"/api/v1/sign/sessions/{tok}/otp").status_code == 200

    tid = uuid.UUID(admin.tenant_id)
    with (
        pytest.raises(RuntimeError, match="outer rollback"),
        tenant_session(tid, databases.owner, uuid.UUID(admin.user_id)) as outer_s,
    ):
        outer_s.add(
            SignEnvelope(
                tenant_id=tid,
                title="Outer Uncommitted Envelope",
                document_sha256="a" * 64,
            )
        )
        outer_s.flush()
        with pytest.raises(ValidationFailed):
            verify_signer_otp(ctx, tok, "000000")
        raise RuntimeError("outer rollback")

    with tenant_session(tid, ctx.engine, None) as check_s:
        uncommitted = check_s.execute(
            select(SignEnvelope).where(SignEnvelope.title == "Outer Uncommitted Envelope")
        ).scalar_one_or_none()
        assert uncommitted is None

        signer = check_s.execute(
            select(SignSigner).where(SignSigner.envelope_id == env_id)
        ).scalar_one()
        assert signer.otp_attempts == 1

        failed_events = list(
            check_s.execute(
                select(SignAuditEvent).where(
                    SignAuditEvent.envelope_id == env_id,
                    SignAuditEvent.event_type == "otp_failed",
                )
            ).scalars()
        )
        assert len(failed_events) == 1
