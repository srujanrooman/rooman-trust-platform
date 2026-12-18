"""Contracts: vendor eligibility events, templates, versions, approvals, signatures, obligations, RLS."""

from __future__ import annotations

import json
import time
import uuid

import pytest
from sqlalchemy import text
from tests.integration.conftest import PASSWORD, Account

from trust.modules.contracts.events import CONSUMER_NAME, handle_vendor_event
from trust.modules.contracts.signature import sign_webhook_payload
from trust.platform.authorization.policy import Principal
from trust.shared.db import tenant_session
from trust.shared.outbox import EventEnvelope, consume_idempotent
from trust.shared.settings import get_settings

pytestmark = pytest.mark.integration

EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
GOOD_BODY = (
    "Supplier Agreement between Acme and Globex.\n"
    "Confidentiality: Both parties keep proprietary information confidential.\n"
    "Termination: Either party may terminate with 30 days notice.\n"
    "Limitation of liability: Aggregate liability is capped at fees paid.\n"
    "Payment terms: Net 30 from invoice.\n"
    "Governing law: Laws of India.\n"
)


def _onboard_active_vendor(
    api, admin: Account, name: str = "Globex Supplies"
) -> tuple[str, Account]:  # type: ignore[no-untyped-def]
    email = f"vendor-{uuid.uuid4().hex[:8]}@globex.example"
    r = api.client.post(
        "/api/v1/vendors",
        headers=admin.auth,
        json={
            "legal_name": name,
            "category": "IT Services",
            "country": "in",
            "contact_name": "Vera",
            "contact_email": email,
        },
    )
    assert r.status_code == 201, r.text
    vid = r.json()["id"]
    assert api.client.post(f"/api/v1/vendors/{vid}/invite", headers=admin.auth).status_code == 200
    c = api.new_client()
    acc = c.post(
        "/api/v1/invitations/accept",
        json={
            "token": api.last_link_token(email),
            "display_name": "Vera",
            "password": PASSWORD,
        },
    )
    assert acc.status_code == 200, acc.text
    tok = acc.json()["access_token"]
    me = c.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"}).json()
    vu = Account(email, PASSWORD, tok, acc.json()["tenant_id"], me["user"]["id"])

    assert (
        api.client.put(
            f"/api/v1/vendors/{vid}", headers=vu.auth, json={"tax_id": "29ABCDE1234F1Z5"}
        ).status_code
        == 200
    )
    docs = {
        "business_registration": b"Certificate of Incorporation\nLegal name: " + name.encode(),
        "tax_registration": b"GSTIN: 29ABCDE1234F1Z5\nValid until: 2099-12-31",
        "bank_proof": b"Bank account number 1234567890 IFSC HDFC0001234",
    }
    for doc_type, payload in docs.items():
        up = api.client.post(
            f"/api/v1/vendors/{vid}/documents",
            headers=vu.auth,
            data={"doc_type": doc_type},
            files={"file": (f"{doc_type}.txt", payload, "text/plain")},
        )
        assert up.status_code == 201, up.text
    assert (
        api.client.post(
            f"/api/v1/vendors/{vid}/onboarding/submit", headers=vu.auth, json={}
        ).status_code
        == 200
    )
    assert (
        api.client.post(
            f"/api/v1/vendors/{vid}/onboarding/start-review", headers=admin.auth, json={}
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
    app_res = api.client.post(
        f"/api/v1/vendors/{vid}/onboarding/approve",
        headers=admin.auth,
        json={"risk_tier": "low"},
    )
    assert app_res.status_code == 200 and app_res.json()["status"] == "active", app_res.text
    return vid, vu


def _create_contract(api, actor: Account, vid: str, **extra) -> dict:  # type: ignore[no-untyped-def]
    payload = {
        "vendor_id": vid,
        "title": "Master Supply Agreement",
        "contract_type": "supplier_agreement",
        "body_text": GOOD_BODY,
        "parties": [
            {
                "party_kind": "vendor",
                "name": "Vera Signer",
                "email": "vera-sign@globex.example",
                "role_label": "Authorized Signatory",
            }
        ],
        **extra,
    }
    r = api.client.post("/api/v1/contracts", headers=actor.auth, json=payload)
    assert r.status_code == 201, r.text
    return r.json()


# ------------------------------------------------------------ vendor eligibility & outbox/inbox


def test_vendor_must_be_active_and_outbox_events_drive_eligibility(api, databases) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup("Elig Org")
    draft_v = api.client.post(
        "/api/v1/vendors",
        headers=admin.auth,
        json={"legal_name": "Draft Co", "contact_name": "D", "contact_email": "d@d.example"},
    ).json()
    # Non-active vendor is refused with VENDOR_NOT_ACTIVE (422).
    bad = api.client.post(
        "/api/v1/contracts",
        headers=admin.auth,
        json={
            "vendor_id": draft_v["id"],
            "title": "Blocked",
            "contract_type": "msa",
            "body_text": GOOD_BODY,
        },
    )
    assert bad.status_code == 422 and bad.json()["code"] == "VENDOR_NOT_ACTIVE"

    vid, _ = _onboard_active_vendor(api, admin)
    elig = api.client.get("/api/v1/contracts/eligible-vendors", headers=admin.auth).json()["items"]
    assert any(e["vendor_id"] == vid and e["vendor_status"] == "active" for e in elig)

    c = _create_contract(api, admin, vid)
    # Suspending the vendor propagates via outbox/inbox and flags open contracts.
    susp = api.client.post(
        f"/api/v1/vendors/{vid}/onboarding/suspend",
        headers=admin.auth,
        json={"reason": "audit hold"},
    )
    assert susp.status_code == 200
    detail = api.client.get(f"/api/v1/contracts/{c['id']}", headers=admin.auth).json()
    assert detail["vendor_status_flag"] == "suspended"

    # Advancing a contract for a suspended vendor is blocked.
    r_sub = api.client.post(
        f"/api/v1/contracts/{c['id']}/actions/submit-review", headers=admin.auth, json={}
    )
    assert r_sub.status_code == 422 and r_sub.json()["code"] == "VENDOR_NOT_ACTIVE"

    # Idempotency check: delivering the same event_id a second time is ignored by inbox_processed.
    tid = uuid.UUID(admin.tenant_id)
    ev = EventEnvelope(
        event_id=uuid.uuid4(),
        type="vendor.onboarding.active",
        schema_version=1,
        tenant_id=tid,
        payload={"vendor_id": vid, "status": "active"},
        correlation_id="cid-dedupe",
    )
    with tenant_session(tid, databases.app) as s:
        assert consume_idempotent(s, CONSUMER_NAME, ev, handle_vendor_event) is True
        assert consume_idempotent(s, CONSUMER_NAME, ev, handle_vendor_event) is False


# ------------------------------------------------------------ templates, clauses, versions, diffs


def test_templates_clauses_versions_diff_and_amendment(api) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup("Templates Org")
    vid, _ = _onboard_active_vendor(api, admin)

    # Draft template cannot be used to generate a contract.
    tmpl = api.client.post(
        "/api/v1/contract-templates",
        headers=admin.auth,
        json={
            "name": "Standard Supplier MSA",
            "contract_type": "supplier_agreement",
            "body_template": "Supplier Agreement: {{title}}\n" + GOOD_BODY,
        },
    ).json()
    draft_err = api.client.post(
        "/api/v1/contracts",
        headers=admin.auth,
        json={
            "vendor_id": vid,
            "title": "From Draft",
            "contract_type": "supplier_agreement",
            "template_id": tmpl["id"],
        },
    )
    assert draft_err.status_code == 422 and draft_err.json()["code"] == "TEMPLATE_NOT_APPROVED"

    # Approve template and clause library item, then generate contract.
    assert (
        api.client.post(
            f"/api/v1/contract-templates/{tmpl['id']}/approve", headers=admin.auth, json={}
        ).status_code
        == 200
    )
    lib = api.client.post(
        "/api/v1/clause-library",
        headers=admin.auth,
        json={
            "key": "audit_rights",
            "title": "Audit Rights",
            "category": "compliance",
            "body": "Customer may audit vendor compliance annually.",
        },
    ).json()
    assert (
        api.client.post(
            f"/api/v1/clause-library/{lib['id']}/approve", headers=admin.auth, json={}
        ).status_code
        == 200
    )

    c = api.client.post(
        "/api/v1/contracts",
        headers=admin.auth,
        json={
            "vendor_id": vid,
            "title": "MSA 2026",
            "contract_type": "supplier_agreement",
            "template_id": tmpl["id"],
            "clause_library_item_ids": [lib["id"]],
        },
    ).json()
    assert c["current_version_no"] == 1

    # Create immutable v2 and diff v1 -> v2.
    v2 = api.client.post(
        f"/api/v1/contracts/{c['id']}/versions",
        headers=admin.auth,
        json={"body_text": GOOD_BODY + "\nSLA: 99.9% uptime.", "summary": "Added SLA"},
    )
    assert v2.status_code == 201 and v2.json()["version_no"] == 2
    diff = api.client.get(
        f"/api/v1/contracts/{c['id']}/versions/compare?from_version=1&to_version=2",
        headers=admin.auth,
    )
    assert diff.status_code == 200 and diff.json()["added_lines"] >= 1

    # Upload clean and unsafe documents to v2.
    bad_up = api.client.post(
        f"/api/v1/contracts/{c['id']}/versions/2/documents",
        headers=admin.auth,
        files={"file": ("eicar.txt", EICAR, "text/plain")},
    )
    assert bad_up.status_code == 201 and bad_up.json()["document_status"] == "rejected"
    assert (
        api.client.get(
            f"/api/v1/contracts/{c['id']}/versions/2/documents/download", headers=admin.auth
        ).status_code
        == 404
    )

    good_up = api.client.post(
        f"/api/v1/contracts/{c['id']}/versions/2/documents",
        headers=admin.auth,
        files={"file": ("agreement.txt", GOOD_BODY.encode(), "text/plain")},
    )
    assert good_up.status_code == 201 and good_up.json()["document_status"] == "released"
    dl = api.client.get(
        f"/api/v1/contracts/{c['id']}/versions/2/documents/download", headers=admin.auth
    )
    assert dl.status_code == 200
    assert dl.headers["content-disposition"].startswith("attachment;")
    assert dl.headers["x-content-type-options"] == "nosniff"

    # Linked amendment.
    amend = _create_contract(
        api,
        admin,
        vid,
        title="MSA 2026 Amendment 1",
        parent_contract_id=c["id"],
        relationship_kind="amendment",
    )
    assert amend["parent_contract_id"] == c["id"] and amend["relationship_kind"] == "amendment"


# ------------------------------------------------------------ full lifecycle, sequential approval, signature & obligations


def test_full_contract_lifecycle_signature_webhook_and_obligations(api) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup("Contracts Lifecycle Org")
    pm = api.invite_and_accept(admin, ["procurement_manager"])
    approver = api.invite_and_accept(admin, ["contract_approver"])
    vid, vu = _onboard_active_vendor(api, admin)

    # Enable contract_four_eyes on tenant.
    assert (
        api.client.put(
            "/api/v1/tenants/current/settings",
            headers=admin.auth,
            json={"contract_four_eyes": True, "contract_approval_threshold": 50000},
        ).status_code
        == 200
    )

    # Procurement manager drafts a high-value contract (>= 50,000 => 2 sequential approval stages).
    c = _create_contract(
        api,
        pm,
        vid,
        value_amount="75000.00",
        value_currency="INR",
        start_on="2026-01-01",
        end_on="2027-01-01",
    )
    cid = c["id"]

    # Add & resolve comment; review advisory AI suggestion.
    cm = api.client.post(
        f"/api/v1/contracts/{cid}/comments",
        headers=pm.auth,
        json={"body": "Please verify governing law jurisdiction."},
    )
    assert cm.status_code == 201
    assert (
        api.client.post(
            f"/api/v1/contracts/{cid}/comments/{cm.json()['id']}/resolve",
            headers=pm.auth,
            json={},
        ).status_code
        == 200
    )
    suggs = api.client.get(f"/api/v1/contracts/{cid}/ai-suggestions", headers=pm.auth).json()[
        "items"
    ]
    assert suggs and suggs[0]["method"] == "rule-based-v1"
    rev = api.client.post(
        f"/api/v1/contracts/ai-suggestions/{suggs[0]['id']}/review",
        headers=pm.auth,
        json={"decision": "accept"},
    )
    assert rev.status_code == 200 and rev.json()["status"] == "accepted"

    # Submit for review -> submit for approval (creates 2 sequential stages).
    assert (
        api.client.post(
            f"/api/v1/contracts/{cid}/actions/submit-review", headers=pm.auth, json={}
        ).status_code
        == 200
    )
    assert (
        api.client.post(
            f"/api/v1/contracts/{cid}/actions/submit-approval", headers=pm.auth, json={}
        ).status_code
        == 200
    )

    # Four-eyes blocks author from approving Stage 1; pm lacks contract.approve (403); admin approves Stage 1.
    assert (
        api.client.post(
            f"/api/v1/contracts/{cid}/approve",
            headers=pm.auth,
            json={"decision": "approve"},
        ).status_code
        == 403
    )
    # Approver cannot skip Stage 1 (which requires procurement_manager / admin).
    assert (
        api.client.post(
            f"/api/v1/contracts/{cid}/approve",
            headers=approver.auth,
            json={"decision": "approve"},
        ).status_code
        == 403
    )
    s1 = api.client.post(
        f"/api/v1/contracts/{cid}/approve",
        headers=admin.auth,
        json={"decision": "approve", "comment": "Commercials look good"},
    )
    assert s1.status_code == 200 and s1.json()["status"] == "pending_approval"

    # Stage 2 requires contract_approver (approver approves -> frozen + approved).
    # Same admin cannot approve Stage 2 because multi-stage requires distinct humans.
    s2_same = api.client.post(
        f"/api/v1/contracts/{cid}/approve",
        headers=admin.auth,
        json={"decision": "approve"},
    )
    assert s2_same.status_code == 409 and s2_same.json()["code"] == "DISTINCT_APPROVER_REQUIRED"
    s2 = api.client.post(
        f"/api/v1/contracts/{cid}/approve",
        headers=approver.auth,
        json={"decision": "approve", "comment": "Approved for execution"},
    )
    assert s2.status_code == 200 and s2.json()["status"] == "approved"

    # Editing or adding a new version while approved is blocked (frozen).
    assert (
        api.client.post(
            f"/api/v1/contracts/{cid}/versions",
            headers=pm.auth,
            json={"body_text": "tamper"},
        ).status_code
        == 409
    )

    # Send for signature -> status is out_for_signature (NOT executed yet!).
    sig = api.client.post(
        f"/api/v1/contracts/{cid}/send-for-signature",
        headers=admin.auth,
        json={
            "signers": [
                {"name": "Vera", "email": "vera@globex.example", "role": "Vendor"},
                {"name": "Ada", "email": "ada@acme.example", "role": "Buyer"},
            ]
        },
    )
    assert sig.status_code == 200 and sig.json()["contract_status"] == "out_for_signature"
    env_id = sig.json()["provider_envelope_id"]

    # Bad webhook signature / stale timestamp rejected; valid HMAC webhook transitions to partially_signed -> executed.
    secret = get_settings().signature_webhook_secret.get_secret_value()
    wh_body = json.dumps(
        {
            "delivery_id": "del-partial-1",
            "tenant_id": admin.tenant_id,
            "envelope_id": env_id,
            "event_type": "signer.signed",
            "signer_email": "vera@globex.example",
        }
    ).encode()
    assert (
        api.client.post(
            "/api/v1/contracts/signature-webhooks/sandbox",
            content=wh_body,
            headers={"X-Trust-Signature": "v1=bad", "X-Trust-Timestamp": str(int(time.time()))},
        ).status_code
        == 403
    )
    ts = int(time.time())
    res_partial = api.client.post(
        "/api/v1/contracts/signature-webhooks/sandbox",
        content=wh_body,
        headers={
            "X-Trust-Signature": sign_webhook_payload(secret, ts, wh_body),
            "X-Trust-Timestamp": str(ts),
        },
    )
    assert (
        res_partial.status_code == 200
        and res_partial.json()["contract_status"] == "partially_signed"
    )

    # Second signer signs -> completes envelope, stores evidence, transitions contract to executed.
    done = api.client.post(
        f"/api/v1/contracts/{cid}/signature-sandbox-event",
        headers=admin.auth,
        json={"event_type": "envelope.completed"},
    )
    assert done.status_code == 200 and done.json()["contract_status"] == "executed"

    ev_dl = api.client.get(f"/api/v1/contracts/{cid}/signature-evidence", headers=admin.auth)
    assert ev_dl.status_code == 200 and b"SIGNATURE EXECUTION CERTIFICATE" in ev_dl.content

    # External vendor can now view their executed contract & download evidence, but cannot see internal comments/AI.
    ext_list = api.client.get("/api/v1/contracts", headers=vu.auth).json()["items"]
    assert [x["id"] for x in ext_list] == [cid]
    assert api.client.get(f"/api/v1/contracts/{cid}/comments", headers=vu.auth).status_code == 403
    assert (
        api.client.get(f"/api/v1/contracts/{cid}/ai-suggestions", headers=vu.auth).status_code
        == 403
    )
    assert (
        api.client.get(f"/api/v1/contracts/{cid}/signature-evidence", headers=vu.auth).status_code
        == 200
    )

    # Obligations + reminder + completion + dashboard.
    ob = api.client.post(
        f"/api/v1/contracts/{cid}/obligations",
        headers=pm.auth,
        json={"title": "Annual SOC2 certificate", "due_on": "2026-06-01", "recurrence": "annual"},
    )
    assert ob.status_code == 201
    oid = ob.json()["id"]
    assert (
        api.client.post(
            f"/api/v1/contracts/{cid}/obligations/{oid}/remind", headers=pm.auth, json={}
        ).status_code
        == 200
    )
    comp = api.client.put(
        f"/api/v1/contracts/{cid}/obligations/{oid}",
        headers=pm.auth,
        json={"status": "completed", "evidence_note": "Certificate verified"},
    )
    assert comp.status_code == 200 and comp.json()["status"] == "completed"

    dash = api.client.get("/api/v1/contracts/dashboard", headers=admin.auth).json()
    assert dash["by_status"]["executed"] == 1


# ------------------------------------------------------------ tenant isolation, RLS, and human-only


def test_cross_tenant_isolation_api_and_rls_on_all_contract_tables(api, databases) -> None:  # type: ignore[no-untyped-def]
    a = api.signup("Tenant A")
    b = api.signup("Tenant B")
    vid, _ = _onboard_active_vendor(api, a)
    c = _create_contract(api, a, vid)
    cid = c["id"]

    # Tenant B gets empty lists and 404 on every Tenant A contract endpoint.
    assert api.client.get("/api/v1/contracts", headers=b.auth).json()["items"] == []
    for method, url in (
        ("GET", f"/api/v1/contracts/{cid}"),
        ("PUT", f"/api/v1/contracts/{cid}"),
        ("POST", f"/api/v1/contracts/{cid}/versions"),
        ("GET", f"/api/v1/contracts/{cid}/comments"),
        ("GET", f"/api/v1/contracts/{cid}/obligations"),
        ("GET", f"/api/v1/contracts/{cid}/ai-suggestions"),
        ("POST", f"/api/v1/contracts/{cid}/actions/submit-review"),
        ("POST", f"/api/v1/contracts/{cid}/send-for-signature"),
    ):
        r = api.client.request(
            method,
            url,
            headers=b.auth,
            json={"title": "Valid contract title", "body_text": "x"}
            if method in ("PUT", "POST")
            else None,
        )
        assert r.status_code == 404, (method, url, r.status_code)

    # Database-level RLS check across every contract table.
    tb = uuid.UUID(b.tenant_id)
    with tenant_session(tb, databases.app) as s:
        for tbl in (
            "vendor_eligibility_cache",
            "contract",
            "contract_version",
            "contract_party",
            "contract_ai_suggestion",
        ):
            assert s.execute(text(f"SELECT count(*) FROM {tbl}")).scalar() == 0


def test_human_only_and_four_eyes_author_block(api) -> None:  # type: ignore[no-untyped-def]
    from trust.modules.contracts import execution, service
    from trust.platform.context import build_context

    admin = api.signup("Human Gate Org")
    vid, _ = _onboard_active_vendor(api, admin)
    assert (
        api.client.put(
            "/api/v1/tenants/current/settings",
            headers=admin.auth,
            json={"contract_four_eyes": True},
        ).status_code
        == 200
    )
    c = _create_contract(api, admin, vid)
    cid = c["id"]
    api.client.post(f"/api/v1/contracts/{cid}/actions/submit-review", headers=admin.auth, json={})
    api.client.post(f"/api/v1/contracts/{cid}/actions/submit-approval", headers=admin.auth, json={})

    # Same author cannot approve when contract_four_eyes is enabled.
    four = api.client.post(
        f"/api/v1/contracts/{cid}/approve",
        headers=admin.auth,
        json={"decision": "approve"},
    )
    assert four.status_code == 409 and four.json()["code"] == "FOUR_EYES_REQUIRED"

    # Non-human AI principal is rejected on approve, send_for_signature, and ai.result.review.
    ai_principal = Principal(
        user_id=uuid.UUID(admin.user_id),
        tenant_id=uuid.UUID(admin.tenant_id),
        session_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind="ai",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset(
            {"contract.approve", "contract.send_for_signature", "ai.result.review"}
        ),
        is_platform_admin=False,
        correlation_id="ai-cid",
    )
    ctx = build_context(get_settings(), engine=api.client.app.state.ctx.engine)
    from trust.shared.errors import Forbidden

    with pytest.raises(Forbidden):
        service.approve_stage(ctx, ai_principal, uuid.UUID(cid), decision="approve")
    with pytest.raises(Forbidden):
        execution.send_for_signature(ctx, ai_principal, uuid.UUID(cid))
    with pytest.raises(Forbidden):
        service.review_suggestion(ctx, ai_principal, uuid.uuid4(), "accept")


def test_negotiation_rounds_api_and_tenant_isolation(api) -> None:  # type: ignore[no-untyped-def]
    admin_a = api.signup("NR API A")
    admin_b = api.signup("NR API B")
    vid, vu = _onboard_active_vendor(api, admin_a)
    cid = _create_contract(api, admin_a, vid)["id"]

    # Initially empty
    r0 = api.client.get(f"/api/v1/contracts/{cid}/negotiation-rounds", headers=admin_a.auth)
    assert r0.status_code == 200 and r0.json()["items"] == []

    # External vendor accounts are forbidden from negotiation rounds -> 403
    assert (
        api.client.get(f"/api/v1/contracts/{cid}/negotiation-rounds", headers=vu.auth).status_code
        == 403
    )
    assert (
        api.client.post(
            f"/api/v1/contracts/{cid}/negotiation-rounds",
            headers=vu.auth,
            json={"title": "Vendor Attempt"},
        ).status_code
        == 403
    )

    # Invalid title -> 422
    bad = api.client.post(
        f"/api/v1/contracts/{cid}/negotiation-rounds",
        headers=admin_a.auth,
        json={"title": "   "},
    )
    assert bad.status_code == 422

    # Create round -> 201
    created = api.client.post(
        f"/api/v1/contracts/{cid}/negotiation-rounds",
        headers=admin_a.auth,
        json={"title": "Redline Round 1"},
    )
    assert created.status_code == 201
    body = created.json()
    assert body["round_no"] == 1 and body["status"] == "open" and body["title"] == "Redline Round 1"

    # List returns created round
    r1 = api.client.get(f"/api/v1/contracts/{cid}/negotiation-rounds", headers=admin_a.auth)
    assert r1.status_code == 200 and len(r1.json()["items"]) == 1

    # Close round -> 200; closing again -> 409; missing round -> 404
    closed = api.client.post(
        f"/api/v1/contracts/{cid}/negotiation-rounds/1/close",
        headers=admin_a.auth,
        json={"summary": "Agreed on liability cap"},
    )
    assert closed.status_code == 200
    assert closed.json()["status"] == "closed"
    assert closed.json()["summary"] == "Agreed on liability cap"

    again = api.client.post(
        f"/api/v1/contracts/{cid}/negotiation-rounds/1/close",
        headers=admin_a.auth,
        json={},
    )
    assert again.status_code == 409

    missing_round = api.client.post(
        f"/api/v1/contracts/{cid}/negotiation-rounds/99/close",
        headers=admin_a.auth,
        json={},
    )
    assert missing_round.status_code == 404

    # Cross-tenant isolation -> 404; invalid UUID -> 422; missing contract -> 404
    assert (
        api.client.get(
            f"/api/v1/contracts/{cid}/negotiation-rounds", headers=admin_b.auth
        ).status_code
        == 404
    )
    assert (
        api.client.post(
            f"/api/v1/contracts/{cid}/negotiation-rounds",
            headers=admin_b.auth,
            json={"title": "Hijack"},
        ).status_code
        == 404
    )
    assert (
        api.client.get(
            "/api/v1/contracts/not-a-uuid/negotiation-rounds", headers=admin_a.auth
        ).status_code
        == 422
    )
    assert (
        api.client.get(
            f"/api/v1/contracts/{uuid.uuid4()}/negotiation-rounds", headers=admin_a.auth
        ).status_code
        == 404
    )


def test_contract_list_is_paged_sorted_bounded_and_tenant_scoped(api) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup("Contract Paging Org")
    vid, _ = _onboard_active_vendor(api, admin)
    for title in ("Charlie MSA", "Alpha MSA", "Bravo MSA"):
        _create_contract(api, admin, vid, title=title)

    def get(query: str = ""):  # type: ignore[no-untyped-def]
        return api.client.get(f"/api/v1/contracts{query}", headers=admin.auth)

    default = get().json()
    assert default["total"] == 3 and default["limit"] == 50 and default["offset"] == 0
    assert len(default["items"]) == 3

    page1 = get("?limit=2&offset=0&sort=title&order=asc").json()
    assert [c["title"] for c in page1["items"]] == ["Alpha MSA", "Bravo MSA"]
    assert page1["total"] == 3 and page1["limit"] == 2
    page2 = get("?limit=2&offset=2&sort=title&order=asc").json()
    assert [c["title"] for c in page2["items"]] == ["Charlie MSA"]
    assert page2["offset"] == 2
    assert get("?limit=2&offset=4&sort=title&order=asc").json()["items"] == []

    desc = get("?sort=title&order=desc").json()
    assert [c["title"] for c in desc["items"]] == ["Charlie MSA", "Bravo MSA", "Alpha MSA"]

    # total reflects the filter, not the page
    assert get("?q=alpha&limit=1").json()["total"] == 1

    # out-of-range paging and unknown sort keys are rejected
    for bad in ("?limit=0", "?limit=101", "?offset=-1", "?sort=password", "?order=sideways"):
        assert get(bad).status_code == 422, bad

    # another tenant sees none of these contracts and a zero total
    other = api.signup("Contract Paging Other Org")
    theirs = api.client.get("/api/v1/contracts", headers=other.auth).json()
    assert theirs["total"] == 0 and theirs["items"] == []
