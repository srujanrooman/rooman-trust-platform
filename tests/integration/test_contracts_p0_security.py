"""P0 security regression tests for Contracts (roadmap ROAD-P0-01 .. P0-07).

All tests run against real PostgreSQL with the runtime ``trust_app`` role (RLS enforced).
"""

from __future__ import annotations

import uuid

import pytest
from starlette.websockets import WebSocketDisconnect

from tests.integration.test_contracts import _onboard_active_vendor

pytestmark = pytest.mark.integration


def _new_contract(api, admin, vid: str, title: str = "P0 Contract") -> str:  # type: ignore[no-untyped-def]
    r = api.client.post(
        "/api/v1/contracts",
        headers=admin.auth,
        json={
            "vendor_id": vid,
            "title": title,
            "contract_type": "msa",
            "body_text": "Confidentiality, payment terms, termination, liability cap, indemnity.",
            "value_amount": 150000,
            "start_on": "2026-01-01",
            "end_on": "2027-12-31",
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _action(api, acct, cid: str, action: str, body: dict | None = None):  # type: ignore[no-untyped-def]
    return api.client.post(
        f"/api/v1/contracts/{cid}/actions/{action}", headers=acct.auth, json=body or {}
    )


def _to_pending_approval(api, admin, cid: str, required_role: str = "tenant_admin") -> None:  # type: ignore[no-untyped-def]
    assert _action(api, admin, cid, "submit-review").status_code == 200
    r = _action(
        api,
        admin,
        cid,
        "submit-approval",
        {"stages": [{"stage_name": "Sign-off", "required_role": required_role}]},
    )
    assert r.status_code == 200, r.text


def _share(api, admin, cid: str, permission: str = "redline") -> str:  # type: ignore[no-untyped-def]
    r = api.client.post(
        f"/api/v1/contracts/{cid}/share-links",
        headers=admin.auth,
        json={
            "recipient_email": "counsel@counterparty.example",
            "recipient_name": "Counterparty Counsel",
            "permission": permission,
            "expires_in_days": 7,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["share_token"]


# --------------------------------------------------------------------------- P0-01 WebSocket


def test_collab_viewer_cannot_broadcast_drafts_and_gets_4403(api) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup(org="WS Authz Org")
    vid, _ = _onboard_active_vendor(api, admin, "WS Vendor")
    cid = _new_contract(api, admin, vid)
    viewer = api.invite_and_accept(admin, ["auditor"])  # contract.read only

    with (
        api.client.websocket_connect(
            f"/api/v1/contracts/{cid}/collab?token={admin.token}"
        ) as editor,
        api.client.websocket_connect(f"/api/v1/contracts/{cid}/collab?token={viewer.token}") as ro,
    ):
        # The viewer may connect (presence) but its draft_sync is refused with close code 4403.
        ro.send_json({"type": "draft_sync", "body_text": "pwn", "rich_html": "<p>pwn</p>"})
        with pytest.raises(WebSocketDisconnect) as exc:
            for _ in range(5):
                ro.receive_json()
        assert exc.value.code == 4403

        # ...and nothing from the viewer ever reaches the editor.
        editor.send_json({"type": "draft_sync", "body_text": "ok", "rich_html": "<p>ok</p>"})
        seen = []
        for _ in range(3):
            try:
                seen.append(editor.receive_json())
            except WebSocketDisconnect:
                break
            if seen[-1].get("type") == "draft_sync":
                break
        assert not any(f.get("body_text") == "pwn" for f in seen)


def test_collab_editor_draft_sync_is_sanitized_for_peers(api) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup(org="WS Sanitize Org")
    vid, _ = _onboard_active_vendor(api, admin, "WS Vendor 2")
    cid = _new_contract(api, admin, vid)
    peer = api.invite_and_accept(admin, ["auditor"])
    payload = (
        '<p onclick="alert(1)">hi</p><script>steal()</script><img src=x onerror=alert(1)>'
        '<a href="javascript:evil()">l</a><svg onload=alert(1)></svg>'
    )
    with (
        api.client.websocket_connect(f"/api/v1/contracts/{cid}/collab?token={admin.token}") as ws1,
        api.client.websocket_connect(f"/api/v1/contracts/{cid}/collab?token={peer.token}") as ws2,
    ):
        ws1.send_json({"type": "draft_sync", "body_text": "t", "rich_html": payload})
        draft = None
        for _ in range(4):
            f = ws2.receive_json()
            if f.get("type") == "draft_sync":
                draft = f
                break
        assert draft is not None
        html = draft["rich_html"]
        for bad in ("<script", "onclick", "onerror", "onload", "javascript:", "<img", "<svg"):
            assert bad not in html.lower()
        assert "<p>hi</p>" in html


def test_collab_malformed_frames_do_not_crash_and_are_not_broadcast(api) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup(org="WS Malformed Org")
    vid, _ = _onboard_active_vendor(api, admin, "WS Vendor 3")
    cid = _new_contract(api, admin, vid)
    with api.client.websocket_connect(f"/api/v1/contracts/{cid}/collab?token={admin.token}") as ws:
        ws.receive_json()  # own presence frame
        ws.send_text("not json at all")
        assert ws.receive_json() == {"type": "error", "code": "invalid_message"}
        ws.send_json(["a", "list"])
        assert ws.receive_json()["code"] == "invalid_message"
        ws.send_json({"type": "draft_sync", "body_text": 123, "rich_html": {"x": 1}})
        assert ws.receive_json()["code"] == "invalid_message"
        # a valid frame afterwards still works (connection survived)
        ws.send_json({"type": "draft_sync", "body_text": "fine", "rich_html": "<p>x</p>"})
        # repeated garbage closes the socket with 1003
        for _ in range(5):
            ws.send_text("{bad")
        with pytest.raises(WebSocketDisconnect) as exc:
            for _ in range(10):
                ws.receive_json()
        assert exc.value.code == 1003


def test_collab_rejects_cross_tenant_and_external_users(api) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup(org="WS Tenant A")
    other = api.signup(org="WS Tenant B")
    vid, vendor_user = _onboard_active_vendor(api, admin, "WS Vendor 4")
    cid = _new_contract(api, admin, vid)
    for token in (other.token, vendor_user.token):
        with (
            pytest.raises(WebSocketDisconnect) as exc,
            api.client.websocket_connect(f"/api/v1/contracts/{cid}/collab?token={token}"),
        ):
            pass
        assert exc.value.code == 4403


def test_collab_draft_sync_refused_once_contract_is_not_editable(api) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup(org="WS Frozen Org")
    vid, _ = _onboard_active_vendor(api, admin, "WS Vendor 5")
    cid = _new_contract(api, admin, vid)
    _to_pending_approval(api, admin, cid)  # pending_approval is not editable
    with api.client.websocket_connect(f"/api/v1/contracts/{cid}/collab?token={admin.token}") as ws:
        ws.receive_json()
        ws.send_json({"type": "draft_sync", "body_text": "late", "rich_html": "<p>late</p>"})
        assert ws.receive_json() == {"type": "error", "code": "contract_not_editable"}


# --------------------------------------------------------------------------- P0-02 share leak


def test_external_share_link_never_exposes_internal_comments_or_redlines(api) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup(org="Share Leak Org")
    vid, _ = _onboard_active_vendor(api, admin, "Share Vendor")
    cid = _new_contract(api, admin, vid)
    secret = "INTERNAL-ONLY: walk-away price is 80k"
    assert (
        api.client.post(
            f"/api/v1/contracts/{cid}/comments", headers=admin.auth, json={"body": secret}
        ).status_code
        == 201
    )
    assert (
        api.client.post(
            f"/api/v1/contracts/{cid}/redlines",
            headers=admin.auth,
            json={
                "section_label": "Price",
                "original_text": "100k",
                "proposed_text": "90k",
                "rationale": secret,
            },
        ).status_code
        == 201
    )
    token = _share(api, admin, cid)
    assert (
        api.client.post(
            f"/api/v1/contract-shares/{token}/comments",
            json={"body": "Counterparty note"},
        ).status_code
        == 201
    )
    assert (
        api.client.post(
            f"/api/v1/contract-shares/{token}/redlines",
            json={"proposed_text": "their proposal", "rationale": "ours"},
        ).status_code
        == 201
    )

    acc = api.client.post(f"/api/v1/contract-shares/{token}/access", json={})
    assert acc.status_code == 200, acc.text
    assert secret not in acc.text
    data = acc.json()
    # legitimate external content is preserved...
    assert [c["body"] for c in data["comments"]] == ["Counterparty note"]
    assert all(c["is_external"] for c in data["comments"])
    assert [r["proposed_text"] for r in data["redlines"]] == ["their proposal"]
    assert all(r["is_external"] for r in data["redlines"])
    # ...and the internal author id never appears in the response body
    assert admin.user_id not in acc.text


# --------------------------------------------------------------------------- P0-03 delegation


def test_delegation_requires_stage_role_or_tenant_admin(api) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup(org="Delegation Org")
    vid, _ = _onboard_active_vendor(api, admin, "Deleg Vendor")
    cid = _new_contract(api, admin, vid)
    outsider = api.invite_and_accept(admin, ["contract_approver"])  # approve perm, wrong role
    target = api.invite_and_accept(admin, ["contract_approver"])
    _to_pending_approval(api, admin, cid, required_role="tenant_admin")

    # contract.approve alone is NOT enough to hand over a tenant_admin stage
    denied = api.client.post(
        f"/api/v1/contracts/{cid}/approvals/1/delegate",
        headers=outsider.auth,
        json={"to_user_id": target.user_id},
    )
    assert denied.status_code == 403, denied.text

    ok = api.client.post(
        f"/api/v1/contracts/{cid}/approvals/1/delegate",
        headers=admin.auth,
        json={"to_user_id": target.user_id, "reason": "On leave"},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["delegated_to_user_id"] == target.user_id

    # the current delegate may pass it on (same authority as approving the stage)
    again = api.client.post(
        f"/api/v1/contracts/{cid}/approvals/1/delegate",
        headers=target.auth,
        json={"to_user_id": outsider.user_id},
    )
    assert again.status_code == 200, again.text

    # audit trail: success with metadata, and the denial is recorded even though it rolled back
    events = api.client.get("/api/v1/audit-events?limit=200", headers=admin.auth).json()
    actions = [e["action"] for e in events.get("items", events if isinstance(events, list) else [])]
    assert "contract.approval_delegated" in actions
    assert "contract.approval_delegation_denied" in actions


def test_delegation_validates_delegate_and_stage(api) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup(org="Delegation Validate Org")
    other_org = api.signup(org="Delegation Foreign Org")
    vid, _ = _onboard_active_vendor(api, admin, "Deleg Vendor 2")
    cid = _new_contract(api, admin, vid)
    no_approve = api.invite_and_accept(admin, ["auditor"])
    _to_pending_approval(api, admin, cid, required_role="tenant_admin")

    def delegate(to: str, stage: int = 1):  # type: ignore[no-untyped-def]
        return api.client.post(
            f"/api/v1/contracts/{cid}/approvals/{stage}/delegate",
            headers=admin.auth,
            json={"to_user_id": to},
        )

    assert delegate(admin.user_id).status_code == 422  # self-delegation (ValidationFailed)
    assert delegate(no_approve.user_id).status_code == 422  # lacks contract.approve
    assert delegate(other_org.user_id).status_code == 422  # not a member of this tenant
    assert delegate(str(uuid.uuid4())).status_code == 422  # unknown user
    assert delegate(no_approve.user_id, stage=9).status_code == 404  # no such stage
    bad = api.client.post(
        f"/api/v1/contracts/{cid}/approvals/1/delegate",
        headers=admin.auth,
        json={"to_user_id": "not-a-uuid"},
    )
    assert bad.status_code == 422


# --------------------------------------------------------------------------- P0-04 guards + DB


def test_trust_app_can_rebuild_approval_stages_on_resubmission(api) -> None:  # type: ignore[no-untyped-def]
    """Re-submitting deletes the old stage rows: needs DELETE on contract_approval (0035)."""
    admin = api.signup(org="Rebuild Org")
    vid, _ = _onboard_active_vendor(api, admin, "Rebuild Vendor")
    cid = _new_contract(api, admin, vid)
    _to_pending_approval(api, admin, cid)
    assert _action(api, admin, cid, "request-changes", {"reason": "rework"}).status_code == 200
    assert _action(api, admin, cid, "submit-review").status_code == 200
    again = _action(
        api,
        admin,
        cid,
        "submit-approval",
        {"stages": [{"stage_name": "Second pass", "required_role": "tenant_admin"}]},
    )
    assert again.status_code == 200, again.text


def test_redlines_custom_fields_and_rounds_are_blocked_on_frozen_contracts(api) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup(org="Frozen Org")
    vid, _ = _onboard_active_vendor(api, admin, "Frozen Vendor")
    cid = _new_contract(api, admin, vid)

    # editable: all three mutations work, and an open round + pending redline exist
    rd = api.client.post(
        f"/api/v1/contracts/{cid}/redlines",
        headers=admin.auth,
        json={"section_label": "Liability", "original_text": "x", "proposed_text": "y"},
    )
    assert rd.status_code == 201, rd.text
    rnd = api.client.post(
        f"/api/v1/contracts/{cid}/negotiation-rounds", headers=admin.auth, json={"title": "R1"}
    )
    assert rnd.status_code == 201, rnd.text
    assert (
        api.client.put(
            f"/api/v1/contracts/{cid}/custom-fields",
            headers=admin.auth,
            json={"custom_fields": {"cost_center": "CC-1"}},
        ).status_code
        == 200
    )

    _to_pending_approval(api, admin, cid)  # pending_approval: no longer a working draft

    checks = {
        "create redline": api.client.post(
            f"/api/v1/contracts/{cid}/redlines",
            headers=admin.auth,
            json={"proposed_text": "late"},
        ),
        "decide redline": api.client.post(
            f"/api/v1/contracts/{cid}/redlines/{rd.json()['id']}/decide",
            headers=admin.auth,
            json={"decision": "accept"},
        ),
        "custom fields": api.client.put(
            f"/api/v1/contracts/{cid}/custom-fields",
            headers=admin.auth,
            json={"custom_fields": {"cost_center": "TAMPERED"}},
        ),
        "create round": api.client.post(
            f"/api/v1/contracts/{cid}/negotiation-rounds",
            headers=admin.auth,
            json={"title": "R2"},
        ),
        "close round": api.client.post(
            f"/api/v1/contracts/{cid}/negotiation-rounds/{rnd.json()['round_no']}/close",
            headers=admin.auth,
            json={"summary": "late"},
        ),
    }
    for name, resp in checks.items():
        assert resp.status_code == 409, f"{name}: {resp.status_code} {resp.text}"
        assert resp.json().get("code") == "CONTRACT_NOT_EDITABLE", name

    from sqlalchemy import select
    from trust.modules.contracts.models import Contract
    from trust.shared.db import tenant_session

    ctx = api.client.app.state.ctx
    with tenant_session(uuid.UUID(admin.tenant_id), ctx.engine, uuid.UUID(admin.user_id)) as s:
        fields = s.execute(
            select(Contract.custom_fields).where(Contract.id == uuid.UUID(cid))
        ).scalar_one()
    assert fields == {"cost_center": "CC-1"}  # the rejected write changed nothing


def test_external_share_redline_blocked_when_contract_not_editable(api) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup(org="Frozen Share Org")
    vid, _ = _onboard_active_vendor(api, admin, "Frozen Share Vendor")
    cid = _new_contract(api, admin, vid)
    token = _share(api, admin, cid, "redline")
    ok = api.client.post(
        f"/api/v1/contract-shares/{token}/redlines", json={"proposed_text": "while draft"}
    )
    assert ok.status_code == 201
    _to_pending_approval(api, admin, cid)
    late = api.client.post(
        f"/api/v1/contract-shares/{token}/redlines", json={"proposed_text": "after freeze"}
    )
    assert late.status_code == 409


# --------------------------------------------------------------------------- P0-05 sanitizer (API)


def test_autosave_strips_xss_and_restore_resanitizes(api) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup(org="Sanitize Org")
    vid, _ = _onboard_active_vendor(api, admin, "Sanitize Vendor")
    cid = _new_contract(api, admin, vid)
    r = api.client.put(
        f"/api/v1/contracts/{cid}/autosave",
        headers=admin.auth,
        json={
            "body_text": "Updated contract body that is long enough.",
            "rich_html": '<h3>Title</h3><p style="x">ok</p><iframe src="//e"></iframe>'
            '<a href="data:text/html;base64,AAAA">d</a><b>bold</b>',
        },
    )
    assert r.status_code == 200, r.text
    html = r.json()["rich_html"]
    assert "<iframe" not in html and "data:" not in html and "style=" not in html
    assert "<h3>Title</h3>" in html and "<b>bold</b>" in html


# --------------------------------------------------------------------------- P0-06 schemas


def test_enterprise_endpoints_reject_malformed_bodies_with_422(api) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup(org="Schema Org")
    vid, _ = _onboard_active_vendor(api, admin, "Schema Vendor")
    cid = _new_contract(api, admin, vid)
    c = f"/api/v1/contracts/{cid}"
    cases = [
        ("post", f"{c}/redlines", {"proposed_text": ""}),
        ("post", f"{c}/redlines", {"proposed_text": "x" * 50_001}),
        ("post", f"{c}/redlines", {"proposed_text": "x", "section_label": "s" * 121}),
        ("post", f"{c}/redlines/{uuid.uuid4()}/decide", {"decision": "maybe"}),
        ("post", f"{c}/collaborators", {"user_id": "nope"}),
        ("post", f"{c}/collaborators", {"user_id": str(uuid.uuid4()), "role": "god"}),
        ("post", f"{c}/share-links", {"recipient_email": "bad", "recipient_name": "A"}),
        (
            "post",
            f"{c}/share-links",
            {"recipient_email": "a@b.example", "recipient_name": "A", "permission": "root"},
        ),
        (
            "post",
            f"{c}/share-links",
            {"recipient_email": "a@b.example", "recipient_name": "A", "expires_in_days": 91},
        ),
        ("post", f"{c}/extend", {"extension_days": 0}),
        ("post", f"{c}/extend", {}),
        ("post", f"{c}/negotiation-rounds", {"title": ""}),
        ("post", f"{c}/negotiation-rounds", {}),
        (
            "post",
            f"{c}/witness-attest",
            {"witness_name": "W", "witness_email": "x", "statement": "s"},
        ),
        ("put", f"{c}/autosave", {"body_text": "x" * 200_001}),
        ("put", f"{c}/autosave", {"body_text": "x", "expected_content_sha256": "short"}),
        ("put", f"{c}/custom-fields", {"custom_fields": {"k" * 101: "v"}}),
        ("put", f"{c}/custom-fields", {"custom_fields": "not-a-dict"}),
        ("put", "/api/v1/contracts/notification-preferences", {"renewal_days_before": "soon"}),
        ("post", "/api/v1/contracts/ai/draft", {"contract_type": "pirate-treaty"}),
        ("post", "/api/v1/contracts/retention/purge", {"older_than_days": 0}),
        ("post", "/api/v1/contracts/retention/purge", {"dry_run": "perhaps"}),
        ("post", f"{c}/ai/simplify", {"text": "x" * 200_001}),
        ("post", f"{c}/approvals/1/delegate", {}),
    ]
    for method, url, body in cases:
        resp = getattr(api.client, method)(url, headers=admin.auth, json=body)
        assert resp.status_code == 422, f"{method} {url} {str(body)[:60]} -> {resp.status_code}"


def test_enterprise_endpoints_keep_accepting_existing_payload_shapes(api) -> None:  # type: ignore[no-untyped-def]
    """Backward compatibility: shapes the current web client and older callers send."""
    admin = api.signup(org="Compat Org")
    vid, _ = _onboard_active_vendor(api, admin, "Compat Vendor")
    cid = _new_contract(api, admin, vid)
    c = f"/api/v1/contracts/{cid}"

    # custom fields: nested (client) and legacy flat form
    nested = api.client.put(
        f"{c}/custom-fields", headers=admin.auth, json={"custom_fields": {"a": "1"}}
    )
    assert nested.status_code == 200 and nested.json()["custom_fields"]["a"] == "1"
    flat = api.client.put(f"{c}/custom-fields", headers=admin.auth, json={"b": "2"})
    assert flat.status_code == 200 and flat.json()["custom_fields"] == {"a": "1", "b": "2"}

    # numeric strings are still coerced; unknown extra keys are ignored
    link = api.client.post(
        f"{c}/share-links",
        headers=admin.auth,
        json={
            "recipient_email": "a@b.example",
            "recipient_name": "A",
            "expires_in_days": "7",
            "ignored": True,
        },
    )
    assert link.status_code == 201, link.text

    # optional bodies may be omitted entirely
    assert (
        api.client.post("/api/v1/contracts/retention/purge", headers=admin.auth).status_code == 200
    )
    assert api.client.post(f"{c}/ai/simplify", headers=admin.auth).status_code == 200
    assert (
        api.client.post(
            f"{c}/negotiation-rounds", headers=admin.auth, json={"title": "R1"}
        ).status_code
        == 201
    )
    assert api.client.post(f"{c}/negotiation-rounds/1/close", headers=admin.auth).status_code == 200
    assert (
        api.client.put(
            "/api/v1/contracts/notification-preferences",
            headers=admin.auth,
            json={"renewal_days_before": 14, "approval_reminders": False},
        ).json()["renewal_days_before"]
        == 14
    )


# --------------------------------------------------------------------------- P0-07 render_preview


def test_template_preview_blocked_for_external_vendor_users(api) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup(org="Preview Org")
    vid, vendor_user = _onboard_active_vendor(api, admin, "Preview Vendor")
    api.client.post("/api/v1/contract-templates/seed-predefined", headers=admin.auth)
    tpls = api.client.get("/api/v1/contract-templates?status=approved", headers=admin.auth).json()[
        "items"
    ]
    tid = tpls[0]["id"]
    url = f"/api/v1/contract-templates/{tid}/preview"
    body = {"variables": {"title": "T"}}

    assert api.client.post(url, headers=admin.auth, json=body).status_code == 200  # internal
    ext = api.client.post(url, headers=vendor_user.auth, json=body)
    assert ext.status_code == 403, ext.text
    assert api.client.post(url, json=body).status_code == 401  # unauthenticated

    other = api.signup(org="Preview Other Org")  # another tenant cannot see the template (RLS)
    assert api.client.post(url, headers=other.auth, json=body).status_code == 404

    # external share-link holders have no route to the preview operation at all
    cid = _new_contract(api, admin, vid)
    token = _share(api, admin, cid)
    assert api.client.post(f"/api/v1/contract-shares/{token}/preview", json=body).status_code in (
        404,
        405,
    )
