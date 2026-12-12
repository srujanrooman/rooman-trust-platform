"""Integration tests for Contracts Enterprise capabilities (DB, RLS, API, workers)."""

from __future__ import annotations

import uuid
from datetime import date, timedelta

import pytest
from trust.modules.contracts import enterprise
from trust.modules.contracts.documents import build_docx_bytes

from tests.integration.test_contracts import _onboard_active_vendor


@pytest.mark.integration
def test_enterprise_authoring_redlines_sharing_and_lifecycle(api) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup(org="Enterprise Org")
    vid, _ = _onboard_active_vendor(api, admin, "Enterprise Vendor")

    # 1. Seed predefined templates & preview
    r = api.client.post(
        "/api/v1/contract-templates/seed-predefined", headers=admin.auth
    )
    assert r.status_code == 200, r.text
    assert len(r.json()["items"]) >= 4
    tpls = api.client.get(
        "/api/v1/contract-templates?status=approved", headers=admin.auth
    ).json()["items"]
    msa_tpl = next(t for t in tpls if t["contract_type"] == "msa")
    prev = api.client.post(
        f"/api/v1/contract-templates/{msa_tpl['id']}/preview",
        headers=admin.auth,
        json={
            "variables": {
                "title": "MSA Preview",
                "start_on": "2026-01-01",
                "end_on": "2027-01-01",
            }
        },
    )
    assert prev.status_code == 200, prev.text
    assert "MSA Preview" in prev.json()["rendered_text"]

    # 2. Create contract, autosave rich HTML, import DOCX, export DOCX/PDF, restore v1
    c = api.client.post(
        "/api/v1/contracts",
        headers=admin.auth,
        json={
            "vendor_id": vid,
            "title": "Enterprise MSA",
            "contract_type": "msa",
            "template_id": msa_tpl["id"],
            "value_amount": 50000,
            "start_on": "2026-01-01",
            "end_on": "2026-12-31",
            "renewal_on": "2026-12-01",
        },
    )
    assert c.status_code == 201, c.text
    cid = c.json()["id"]

    auto = api.client.put(
        f"/api/v1/contracts/{cid}/autosave",
        headers=admin.auth,
        json={
            "body_text": "Updated draft text hereinafter referred to as Draft.",
            "rich_html": "<p>Updated</p><script>bad()</script>",
        },
    )
    assert auto.status_code == 200, auto.text
    assert "<script>" not in (auto.json()["rich_html"] or "")
    sha1 = auto.json()["content_sha256"]
    auto2 = api.client.put(
        f"/api/v1/contracts/{cid}/autosave",
        headers=admin.auth,
        json={
            "body_text": "Updated draft text v1b hereinafter referred to as Draft.",
            "expected_content_sha256": sha1,
        },
    )
    assert auto2.status_code == 200
    stale = api.client.put(
        f"/api/v1/contracts/{cid}/autosave",
        headers=admin.auth,
        json={"body_text": "Overwrite attempt", "expected_content_sha256": sha1},
    )
    assert stale.status_code == 409

    docx_bytes = build_docx_bytes(
        "Imported MSA", "Clause 1: Confidentiality and SLA apply."
    )
    imp = api.client.post(
        f"/api/v1/contracts/{cid}/import-docx",
        headers=admin.auth,
        files={
            "file": (
                "imported.docx",
                docx_bytes,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert imp.status_code == 201, imp.text
    assert imp.json()["version_no"] == 2

    exp_pdf = api.client.get(
        f"/api/v1/contracts/{cid}/export?fmt=pdf", headers=admin.auth
    )
    assert exp_pdf.status_code == 200
    assert exp_pdf.content.startswith(b"%PDF-1.4")

    exp_docx = api.client.get(
        f"/api/v1/contracts/{cid}/export?fmt=docx", headers=admin.auth
    )
    assert exp_docx.status_code == 200
    assert exp_docx.content.startswith(b"PK\x03\x04")

    rest = api.client.post(
        f"/api/v1/contracts/{cid}/versions/1/restore", headers=admin.auth
    )
    assert rest.status_code == 201, rest.text
    assert rest.json()["version_no"] == 3

    # 3. Collaborators, custom fields, threaded comments, redlines, AI helpers
    collab = api.invite_and_accept(admin, ["contract_approver"])
    assert (
        api.client.post(
            f"/api/v1/contracts/{cid}/collaborators",
            headers=admin.auth,
            json={"user_id": collab.user_id, "role": "fill_fields"},
        ).status_code
        == 201
    )
    assert (
        api.client.put(
            f"/api/v1/contracts/{cid}/custom-fields",
            headers=admin.auth,
            json={"custom_fields": {"cost_center": "CC-900"}},
        ).status_code
        == 200
    )

    c1 = api.client.post(
        f"/api/v1/contracts/{cid}/comments",
        headers=admin.auth,
        json={"body": "Initial review"},
    )
    assert c1.status_code == 201
    c2 = api.client.post(
        f"/api/v1/contracts/{cid}/comments",
        headers=admin.auth,
        json={"body": "Threaded reply", "parent_comment_id": c1.json()["id"]},
    )
    assert c2.status_code == 201

    rl = api.client.post(
        f"/api/v1/contracts/{cid}/redlines",
        headers=admin.auth,
        json={
            "section_label": "Payment",
            "original_text": "12 months",
            "proposed_text": "6 months",
        },
    )
    assert rl.status_code == 201
    assert (
        api.client.post(
            f"/api/v1/contracts/{cid}/redlines/{rl.json()['id']}/decide",
            headers=admin.auth,
            json={"decision": "accept"},
        ).status_code
        == 200
    )

    assert (
        api.client.post(
            "/api/v1/contracts/ai/draft",
            headers=admin.auth,
            json={"contract_type": "nda", "title": "AI NDA"},
        ).status_code
        == 200
    )
    assert (
        api.client.get(
            f"/api/v1/contracts/{cid}/ai/recommend-clauses", headers=admin.auth
        ).status_code
        == 200
    )
    assert (
        api.client.post(
            f"/api/v1/contracts/{cid}/ai/simplify", headers=admin.auth, json={}
        ).status_code
        == 200
    )

    # 4. External password-protected share link + external comment/redline + revoke
    share = api.client.post(
        f"/api/v1/contracts/{cid}/share-links",
        headers=admin.auth,
        json={
            "recipient_email": "counsel@counterparty.example",
            "recipient_name": "External Counsel",
            "permission": "redline",
            "expires_in_days": 5,
            "password": "ShareSecret1!",
        },
    )
    assert share.status_code == 201, share.text
    stoken = share.json()["share_token"]
    assert (
        api.client.post(
            f"/api/v1/contract-shares/{stoken}/access", json={"password": "wrong"}
        ).status_code
        == 401
    )
    acc = api.client.post(
        f"/api/v1/contract-shares/{stoken}/access", json={"password": "ShareSecret1!"}
    )
    assert acc.status_code == 200
    assert (
        api.client.post(
            f"/api/v1/contract-shares/{stoken}/comments",
            json={"body": "Counterparty note", "password": "ShareSecret1!"},
        ).status_code
        == 201
    )
    assert (
        api.client.post(
            f"/api/v1/contract-shares/{stoken}/redlines",
            json={
                "section_label": "Liability",
                "original_text": "6 months",
                "proposed_text": "9 months",
                "password": "ShareSecret1!",
            },
        ).status_code
        == 201
    )
    links = api.client.get(
        f"/api/v1/contracts/{cid}/share-links", headers=admin.auth
    ).json()["items"]
    assert len(links) == 1
    assert (
        api.client.post(
            f"/api/v1/contracts/{cid}/share-links/{links[0]['id']}/revoke",
            headers=admin.auth,
        ).status_code
        == 200
    )
    assert (
        api.client.post(
            f"/api/v1/contract-shares/{stoken}/access",
            json={"password": "ShareSecret1!"},
        ).status_code
        == 401
    )


@pytest.mark.integration
def test_parallel_delegated_approvals_sequential_signing_recurring_obligations_and_analytics(
    api,
) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup(org="Flow Org")
    vid, _ = _onboard_active_vendor(api, admin, "Flow Vendor")
    app2 = api.invite_and_accept(admin, ["contract_approver"])
    delegate = api.invite_and_accept(admin, ["contract_approver"])

    c = api.client.post(
        "/api/v1/contracts",
        headers=admin.auth,
        json={
            "vendor_id": vid,
            "title": "Parallel Flow Contract",
            "contract_type": "msa",
            "body_text": "Confidentiality, payment terms, termination, liability cap, indemnity.",
            "value_amount": 150000,
            "start_on": "2026-01-01",
            "end_on": (date.today() + timedelta(days=10)).isoformat(),
            "renewal_on": date.today().isoformat(),
        },
    ).json()
    cid = c["id"]

    assert (
        api.client.post(
            f"/api/v1/contracts/{cid}/actions/submit-review",
            headers=admin.auth,
            json={},
        ).status_code
        == 200
    )
    assert (
        api.client.post(
            f"/api/v1/contracts/{cid}/actions/submit-approval",
            headers=admin.auth,
            json={
                "approval_mode": "parallel",
                "stages": [
                    {"stage_name": "Finance", "required_role": "contract_approver"},
                    {"stage_name": "Legal", "required_role": "contract_approver"},
                ],
            },
        ).status_code
        == 200
    )

    # Delegate stage 2 and approve stage 2 BEFORE stage 1 (parallel mode!)
    assert (
        api.client.post(
            f"/api/v1/contracts/{cid}/approvals/2/delegate",
            headers=admin.auth,
            json={"to_user_id": delegate.user_id, "reason": "OOO"},
        ).status_code
        == 200
    )
    assert (
        api.client.post(
            f"/api/v1/contracts/{cid}/approve",
            headers=delegate.auth,
            json={"decision": "approve", "stage_no": 2},
        ).status_code
        == 200
    )
    assert (
        api.client.post(
            f"/api/v1/contracts/{cid}/approve",
            headers=app2.auth,
            json={"decision": "approve", "stage_no": 1},
        ).status_code
        == 200
    )

    # Sequential signing order
    sig = api.client.post(
        f"/api/v1/contracts/{cid}/send-for-signature",
        headers=admin.auth,
        json={
            "signing_order": "sequential",
            "signers": [
                {"name": "First", "email": "first@rooman.example", "role": "org"},
                {"name": "Second", "email": "second@vendor.example", "role": "vendor"},
            ],
        },
    )
    assert sig.status_code == 200, sig.text
    out_of_order = api.client.post(
        f"/api/v1/contracts/{cid}/signature-sandbox-event",
        headers=admin.auth,
        json={"event_type": "signer.signed", "signer_email": "second@vendor.example"},
    )
    assert out_of_order.status_code == 409
    assert (
        api.client.post(
            f"/api/v1/contracts/{cid}/signature-sandbox-event",
            headers=admin.auth,
            json={
                "event_type": "signer.signed",
                "signer_email": "first@rooman.example",
            },
        ).status_code
        == 200
    )
    assert (
        api.client.post(
            f"/api/v1/contracts/{cid}/signature-sandbox-event",
            headers=admin.auth,
            json={
                "event_type": "signer.signed",
                "signer_email": "second@vendor.example",
            },
        ).status_code
        == 200
    )
    signed_pdf = api.client.get(
        f"/api/v1/contracts/{cid}/signed-document", headers=admin.auth
    )
    assert signed_pdf.status_code == 200
    assert signed_pdf.content.startswith(b"%PDF-1.4")

    # Recurring obligation + evidence + extension + letter + calendar + analytics + CSV/PDF export
    ob = api.client.post(
        f"/api/v1/contracts/{cid}/obligations",
        headers=admin.auth,
        json={
            "title": "Monthly SLA Report",
            "due_on": date.today().isoformat(),
            "recurrence": "monthly",
        },
    ).json()
    assert (
        api.client.post(
            f"/api/v1/contracts/{cid}/obligations/{ob['id']}/evidence",
            headers=admin.auth,
            files={"file": ("sla.txt", b"SLA met 99.9%", "text/plain")},
        ).status_code
        == 201
    )
    assert (
        api.client.put(
            f"/api/v1/contracts/{cid}/obligations/{ob['id']}",
            headers=admin.auth,
            json={"status": "completed", "evidence_note": "Verified"},
        ).status_code
        == 200
    )
    obs = api.client.get(
        f"/api/v1/contracts/{cid}/obligations", headers=admin.auth
    ).json()["items"]
    assert len(obs) == 2

    assert (
        api.client.post(
            f"/api/v1/contracts/{cid}/extend",
            headers=admin.auth,
            json={"extension_days": 30},
        ).status_code
        == 200
    )
    letter = api.client.post(
        f"/api/v1/contracts/{cid}/letters/renewal",
        headers=admin.auth,
        json={"reason": "1-year renewal"},
    )
    assert letter.status_code == 200 and letter.content.startswith(b"%PDF-1.4")

    assert (
        len(
            api.client.get("/api/v1/contracts/calendar", headers=admin.auth).json()[
                "items"
            ]
        )
        >= 2
    )
    analytics = api.client.get("/api/v1/contracts/analytics", headers=admin.auth).json()
    assert analytics["total_contracts"] == 1
    assert (
        api.client.get(
            "/api/v1/contracts/reports/contracts/export?fmt=csv", headers=admin.auth
        ).status_code
        == 200
    )
    assert (
        api.client.get(
            "/api/v1/contracts/reports/obligations/export?fmt=pdf", headers=admin.auth
        ).status_code
        == 200
    )

    # Witness attestation permissions + valid attestation
    assert (
        api.client.post(
            f"/api/v1/contracts/{cid}/witness-attest",
            headers=app2.auth,
            json={
                "witness_name": "Unauthorized",
                "witness_email": "no@rooman.example",
                "statement": "Should fail 403",
            },
        ).status_code
        == 403
    )
    wat = api.client.post(
        f"/api/v1/contracts/{cid}/witness-attest",
        headers=admin.auth,
        json={
            "witness_name": "Wally Witness",
            "witness_email": "witness@rooman.example",
            "statement": "Observed both parties execute the agreement.",
        },
    )
    assert wat.status_code == 200, wat.text
    assert wat.json()["witness"]["role"] == "witness"

    # Scheduled worker sweep + idempotency
    ctx = api.client.app.state.ctx
    sweep1 = enterprise.run_scheduled_contract_sweeps(ctx, uuid.UUID(admin.tenant_id))
    sweep2 = enterprise.run_scheduled_contract_sweeps(ctx, uuid.UUID(admin.tenant_id))
    assert sweep1["renewal_alerts"] >= 1
    assert sweep2["renewal_alerts"] == 0
    notifs = api.client.get(
        "/api/v1/contracts/notifications", headers=admin.auth
    ).json()["items"]
    assert len(notifs) >= 1

    # WebSocket collaborative editing & cross-tenant isolation
    other = api.signup(org="Other Collab Org")
    with (
        api.client.websocket_connect(
            f"/api/v1/contracts/{cid}/collab?token={admin.token}"
        ) as ws1,
        api.client.websocket_connect(
            f"/api/v1/contracts/{cid}/collab?token={app2.token}"
        ) as ws2,
    ):
        ws1.send_json(
            {
                "type": "draft_sync",
                "body_text": "Live edit",
                "rich_html": "<p>Live</p>",
            }
        )
        frames = [ws2.receive_json(), ws2.receive_json()]
        assert any(
            f.get("type") == "draft_sync" and f.get("body_text") == "Live edit"
            for f in frames
        )
    with (
        pytest.raises(Exception),  # noqa: B017 - WebSocketDisconnect on 4403
        api.client.websocket_connect(
            f"/api/v1/contracts/{cid}/collab?token={other.token}"
        ),
    ):
        pass

    # Retention purge: authz check, legal hold check, dry_run, live purge, idempotency
    assert (
        api.client.post(
            "/api/v1/contracts/retention/purge",
            headers=app2.auth,
            json={"older_than_days": 365, "dry_run": False},
        ).status_code
        == 403
    )
    assert (
        api.client.post(
            f"/api/v1/contracts/{cid}/actions/terminate",
            headers=admin.auth,
            json={"reason": "End of program"},
        ).status_code
        == 200
    )
    assert (
        api.client.post(
            f"/api/v1/contracts/{cid}/actions/archive",
            headers=admin.auth,
            json={"reason": "Archive for retention"},
        ).status_code
        == 200
    )
    from datetime import UTC, datetime

    from sqlalchemy import text
    from trust.modules.privacy_compliance.models import LegalHold
    from trust.shared.db import tenant_session

    with tenant_session(
        uuid.UUID(admin.tenant_id), ctx.engine, uuid.UUID(admin.user_id)
    ) as s:
        s.execute(
            text(
                "UPDATE contract SET updated_at = NOW() - INTERVAL '400 days' WHERE id = :id"
            ),
            {"id": cid},
        )
        hold = LegalHold(
            tenant_id=uuid.UUID(admin.tenant_id),
            hold_code=f"HOLD-{uuid.uuid4().hex[:8]}",
            scope_module="contracts",
            scope_subject_id=uuid.UUID(cid),
            reason_code="litigation",
            reason="Active litigation hold",
            status="active",
            placed_by=uuid.UUID(admin.user_id),
            placed_at=datetime.now(UTC),
        )
        s.add(hold)
        s.flush()
        hold_id = hold.id

    held_dry = api.client.post(
        "/api/v1/contracts/retention/purge",
        headers=admin.auth,
        json={"older_than_days": 365, "dry_run": False},
    )
    assert (
        held_dry.status_code == 200
        and held_dry.json()["skipped_legal_hold"] == 1
        and held_dry.json()["purged"] == 0
    )

    with tenant_session(
        uuid.UUID(admin.tenant_id), ctx.engine, uuid.UUID(admin.user_id)
    ) as s:
        h = s.get(LegalHold, hold_id)
        assert h is not None
        h.status = "released"
        h.released_by = uuid.UUID(admin.user_id)
        h.released_at = datetime.now(UTC)
        h.release_reason = "Litigation concluded"

    dry = api.client.post(
        "/api/v1/contracts/retention/purge",
        headers=admin.auth,
        json={"older_than_days": 365, "dry_run": True},
    )
    assert (
        dry.status_code == 200
        and dry.json()["matched"] == 1
        and dry.json()["purged"] == 0
    )
    real_purge = api.client.post(
        "/api/v1/contracts/retention/purge",
        headers=admin.auth,
        json={"older_than_days": 365, "dry_run": False},
    )
    assert real_purge.status_code == 200 and real_purge.json()["purged"] == 1
    idem_purge = api.client.post(
        "/api/v1/contracts/retention/purge",
        headers=admin.auth,
        json={"older_than_days": 365, "dry_run": False},
    )
    assert idem_purge.status_code == 200 and idem_purge.json()["purged"] == 0
