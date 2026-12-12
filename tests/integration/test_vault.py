"""Step 17.3 integration tests: Vault lifecycle, grants, human-only reveal, rotation, recovery, RLS."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text
from tests.integration.conftest import PASSWORD, Account, Api

from trust.modules.vault import grants, service
from trust.modules.vault.crypto import EnvVaultKeyProvider, VaultCryptoError
from trust.platform.authorization.policy import Principal
from trust.shared.db import tenant_session
from trust.shared.errors import Forbidden, SessionInvalid

pytestmark = pytest.mark.integration


def _make_platform_admin(api: Api, databases, email: str = "plat_admin@rooman.test") -> Account:  # type: ignore[no-untyped-def]
    admin = api.signup("Platform Root Org")
    with databases.owner.begin() as c:
        c.execute(
            text("UPDATE app_user SET is_platform_admin = true WHERE id = :u"),
            {"u": uuid.UUID(admin.user_id)},
        )
    return admin


def _membership_id(databases, user_id: str, tenant_id: str) -> str:  # type: ignore[no-untyped-def]
    with databases.owner.connect() as c:
        mid = c.execute(
            text("SELECT id FROM membership WHERE user_id = :u AND tenant_id = :t"),
            {"u": uuid.UUID(user_id), "t": uuid.UUID(tenant_id)},
        ).scalar_one()
    return str(mid)


def _invite_external_vendor(api: Api, admin: Account, email: str) -> Account:
    vr = api.client.post(
        "/api/v1/vendors",
        headers=admin.auth,
        json={
            "legal_name": "Vault Ext Vendor",
            "category": "IT Services",
            "country": "in",
            "contact_name": "Vera",
            "contact_email": email,
        },
    )
    assert vr.status_code == 201, vr.text
    vid = vr.json()["id"]
    assert api.client.post(f"/api/v1/vendors/{vid}/invite", headers=admin.auth).status_code == 200
    vc = api.new_client()
    vacc = vc.post(
        "/api/v1/invitations/accept",
        json={"token": api.last_link_token(email), "display_name": "Vera", "password": PASSWORD},
    )
    assert vacc.status_code == 200, vacc.text
    tok = vacc.json()["access_token"]
    me = vc.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"}).json()
    return Account(email, PASSWORD, tok, vacc.json()["tenant_id"], me["user"]["id"])


def test_vault_full_lifecycle_grants_reveal_audit_and_isolation(api: Api, databases) -> None:  # type: ignore[no-untyped-def]
    plat = _make_platform_admin(api, databases)
    admin_a = api.signup("Vault Org A")
    emp_a = api.invite_and_accept(admin_a, ["employee"])
    auditor_a = api.invite_and_accept(admin_a, ["auditor"])
    ext_a = _invite_external_vendor(api, admin_a, f"v-{uuid.uuid4().hex[:6]}@vendor.example")
    admin_b = api.signup("Vault Org B")

    secret_v1 = "sk_live_vault_secret_11111"
    secret_v2 = "sk_live_vault_secret_22222"

    # Unauthenticated fails closed.
    assert api.client.get("/api/v1/vault/items").status_code == 401

    # Employee & external vendor cannot create vault items.
    for denied in (emp_a, ext_a):
        r = api.client.post(
            "/api/v1/vault/items",
            headers=denied.auth,
            json={"kind": "api_key", "name": "Stripe", "secret_value": secret_v1},
        )
        assert r.status_code == 403

    # Tenant admin creates item; response contains metadata only (no secret/ciphertext/nonce/dek).
    cr = api.client.post(
        "/api/v1/vault/items",
        headers=admin_a.auth,
        json={
            "kind": "api_key",
            "name": "Stripe Production",
            "secret_value": secret_v1,
            "description": "Billing key",
            "tags": ["Billing", "Prod"],
        },
    )
    assert cr.status_code == 201, cr.text
    meta = cr.json()
    item_id = meta["id"]
    for forbidden_key in ("secret", "secret_value", "ciphertext", "nonce", "wrapped_dek"):
        assert forbidden_key not in meta
    assert meta["tags"] == ["billing", "prod"]

    # List & get metadata: admin and auditor allowed; employee and external vendor forbidden.
    assert len(api.client.get("/api/v1/vault/items", headers=admin_a.auth).json()["items"]) == 1
    assert len(api.client.get("/api/v1/vault/items", headers=auditor_a.auth).json()["items"]) == 1
    assert api.client.get("/api/v1/vault/items", headers=emp_a.auth).status_code == 403
    assert api.client.get("/api/v1/vault/items", headers=ext_a.auth).status_code == 403

    # Update metadata (admin allowed, auditor forbidden).
    assert (
        api.client.patch(
            f"/api/v1/vault/items/{item_id}",
            headers=auditor_a.auth,
            json={"description": "nope"},
        ).status_code
        == 403
    )
    upd = api.client.patch(
        f"/api/v1/vault/items/{item_id}",
        headers=admin_a.auth,
        json={"description": "Updated billing key", "tags": ["billing"]},
    )
    assert upd.status_code == 200 and upd.json()["description"] == "Updated billing key"

    # tenant_admin cannot assign vault_revealer via tenancy role endpoint (can_grant blocks it).
    emp_mid = _membership_id(databases, emp_a.user_id, admin_a.tenant_id)
    assert (
        api.client.put(
            f"/api/v1/members/{emp_mid}/roles",
            headers=admin_a.auth,
            json={"role_keys": ["employee", "vault_revealer"]},
        ).status_code
        == 403
    )

    # Tenant admin cannot reveal secrets even if they try (lacks vault.item.reveal).
    assert (
        api.client.post(
            f"/api/v1/vault/items/{item_id}/reveal",
            headers=admin_a.auth,
            json={"justification": "trying to reveal without permission"},
        ).status_code
        == 403
    )

    # Platform Admin assigns vault_revealer to emp_a with justification.
    assert (
        api.client.post(
            f"/api/v1/platform/tenants/{admin_a.tenant_id}/members/{emp_mid}/vault-revealer",
            headers=admin_a.auth,
            json={"justification": "non-platform admin should be rejected"},
        ).status_code
        == 403
    )
    assign_r = api.client.post(
        f"/api/v1/platform/tenants/{admin_a.tenant_id}/members/{emp_mid}/vault-revealer",
        headers=plat.auth,
        json={"justification": "Designated on-call secret revealer for billing"},
    )
    assert assign_r.status_code == 200, assign_r.text

    # emp_a now has vault.item.reveal, but STILL cannot reveal without an active item grant!
    assert (
        api.client.post(
            f"/api/v1/vault/items/{item_id}/reveal",
            headers=emp_a.auth,
            json={"justification": "no item grant yet"},
        ).status_code
        == 403
    )

    # emp_a requests access; emp_a cannot approve their own request (403); admin_a approves.
    req_r = api.client.post(
        f"/api/v1/vault/items/{item_id}/access-requests",
        headers=emp_a.auth,
        json={"justification": "Investigating webhook 401 failure", "ttl_hours": 4},
    )
    assert req_r.status_code == 201, req_r.text
    grant_id = req_r.json()["id"]
    assert (
        api.client.post(
            f"/api/v1/vault/grants/{grant_id}/approve",
            headers=emp_a.auth,
            json={"reason": "self approve"},
        ).status_code
        == 403
    )
    app_r = api.client.post(
        f"/api/v1/vault/grants/{grant_id}/approve",
        headers=admin_a.auth,
        json={"reason": "Approved for incident"},
    )
    assert app_r.status_code == 200 and app_r.json()["status"] == "active"

    # Invalid short justification fails 422.
    assert (
        api.client.post(
            f"/api/v1/vault/items/{item_id}/reveal",
            headers=emp_a.auth,
            json={"justification": "no"},
        ).status_code
        == 422
    )

    # Successful reveal returns secret + Cache-Control: no-store + Pragma: no-cache.
    rev = api.client.post(
        f"/api/v1/vault/items/{item_id}/reveal",
        headers=emp_a.auth,
        json={"justification": "Rotating Stripe webhook secret"},
    )
    assert rev.status_code == 200, rev.text
    assert rev.json()["secret"] == secret_v1
    assert "no-store" in rev.headers["cache-control"]
    assert rev.headers["pragma"] == "no-cache"

    # Rotate secret -> new reveal returns secret_v2.
    rot = api.client.post(
        f"/api/v1/vault/items/{item_id}/rotate",
        headers=admin_a.auth,
        json={"secret_value": secret_v2},
    )
    assert rot.status_code == 200
    assert "secret" not in rot.json()
    rev2 = api.client.post(
        f"/api/v1/vault/items/{item_id}/reveal",
        headers=emp_a.auth,
        json={"justification": "Verify rotated Stripe key"},
    )
    assert rev2.status_code == 200 and rev2.json()["secret"] == secret_v2

    # Revoke grant -> subsequent reveal fails 403.
    rvk = api.client.post(
        f"/api/v1/vault/grants/{grant_id}/revoke",
        headers=admin_a.auth,
        json={"reason": "Incident resolved"},
    )
    assert rvk.status_code == 200 and rvk.json()["status"] == "revoked"
    assert (
        api.client.post(
            f"/api/v1/vault/items/{item_id}/reveal",
            headers=emp_a.auth,
            json={"justification": "after revocation"},
        ).status_code
        == 403
    )

    # Cross-tenant isolation: Tenant B sees empty list and 404 on item/grants/access-log/reveal.
    assert api.client.get("/api/v1/vault/items", headers=admin_b.auth).json()["items"] == []
    assert api.client.get(f"/api/v1/vault/items/{item_id}", headers=admin_b.auth).status_code == 404
    assert (
        api.client.get(f"/api/v1/vault/items/{item_id}/grants", headers=admin_b.auth).status_code
        == 404
    )
    assert (
        api.client.get(
            f"/api/v1/vault/items/{item_id}/access-log", headers=admin_b.auth
        ).status_code
        == 404
    )

    # Verify secret material never appears in outbox_event, audit_event, or vault_access_log,
    # and no reveal event was emitted to outbox_event.
    with databases.owner.connect() as c:
        outbox_rows = c.execute(
            text("SELECT type, payload::text FROM outbox_event WHERE tenant_id = :t"),
            {"t": uuid.UUID(admin_a.tenant_id)},
        ).all()
        audit_rows = c.execute(
            text("SELECT action, metadata::text FROM audit_event WHERE tenant_id = :t"),
            {"t": uuid.UUID(admin_a.tenant_id)},
        ).all()
        log_rows = c.execute(
            text("SELECT action, justification FROM vault_access_log WHERE tenant_id = :t"),
            {"t": uuid.UUID(admin_a.tenant_id)},
        ).all()

    outbox_types = [r[0] for r in outbox_rows]
    assert "vault.item.revealed" not in outbox_types
    assert "vault.item.created" in outbox_types and "vault.item.rotated" in outbox_types
    for secret in (secret_v1, secret_v2):
        assert all(secret not in (r[1] or "") for r in outbox_rows)
        assert all(secret not in (r[1] or "") for r in audit_rows)
        assert all(secret not in (r[1] or "") for r in log_rows)
    assert any(r[0] == "reveal" for r in log_rows)


def test_vault_expiry_inactive_member_archive_recovery_and_kek_rotation(
    api: Api, databases
) -> None:  # type: ignore[no-untyped-def]
    plat = _make_platform_admin(api, databases, email="plat2@rooman.test")
    admin = api.signup("Vault Recovery Org")
    emp = api.invite_and_accept(admin, ["employee"])
    emp_mid = _membership_id(databases, emp.user_id, admin.tenant_id)

    # Assign vault_revealer to emp.
    assert (
        api.client.post(
            f"/api/v1/platform/tenants/{admin.tenant_id}/members/{emp_mid}/vault-revealer",
            headers=plat.auth,
            json={"justification": "Authorize emp as vault revealer"},
        ).status_code
        == 200
    )

    cr = api.client.post(
        "/api/v1/vault/items",
        headers=admin.auth,
        json={"kind": "credential", "name": "DB Root", "secret_value": "pg-root-pass"},
    )
    assert cr.status_code == 201
    item_id = cr.json()["id"]

    # Direct grant -> expire in DB -> reveal fails 403 and transitions grant to expired + audited.
    dg = api.client.post(
        f"/api/v1/vault/items/{item_id}/grants",
        headers=admin.auth,
        json={
            "principal_id": emp.user_id,
            "justification": "Short maintenance window",
            "ttl_hours": 1,
        },
    )
    assert dg.status_code == 201
    dg_id = dg.json()["id"]
    with databases.owner.begin() as c:
        c.execute(
            text("UPDATE vault_grant SET expires_at = now() - interval '5 minutes' WHERE id = :g"),
            {"g": uuid.UUID(dg_id)},
        )
    assert (
        api.client.post(
            f"/api/v1/vault/items/{item_id}/reveal",
            headers=emp.auth,
            json={"justification": "attempt with expired grant"},
        ).status_code
        == 403
    )
    with databases.owner.connect() as c:
        assert (
            c.execute(
                text("SELECT status FROM vault_grant WHERE id = :g"), {"g": uuid.UUID(dg_id)}
            ).scalar_one()
            == "expired"
        )

    # Single-admin recovery grant (<=4h) by Platform Admin -> emp can reveal.
    rec = api.client.post(
        f"/api/v1/platform/tenants/{admin.tenant_id}/vault-recovery-grant",
        headers=plat.auth,
        json={
            "item_id": item_id,
            "membership_id": emp_mid,
            "justification": "Single-admin tenant break-glass recovery",
            "ttl_hours": 4,
        },
    )
    assert rec.status_code == 201, rec.text
    assert rec.json()["status"] == "active"

    # Suspending membership immediately blocks reveal (403).
    with databases.owner.begin() as c:
        c.execute(
            text("UPDATE membership SET status = 'suspended' WHERE id = :m"),
            {"m": uuid.UUID(emp_mid)},
        )
    assert (
        api.client.post(
            f"/api/v1/vault/items/{item_id}/reveal",
            headers=emp.auth,
            json={"justification": "suspended member attempt"},
        ).status_code
        == 403
    )

    # Reactivate emp -> reveal succeeds -> archive item -> reveal fails 409.
    with databases.owner.begin() as c:
        c.execute(
            text("UPDATE membership SET status = 'active' WHERE id = :m"),
            {"m": uuid.UUID(emp_mid)},
        )
    assert (
        api.client.post(
            f"/api/v1/vault/items/{item_id}/reveal",
            headers=emp.auth,
            json={"justification": "Recovery reveal verified"},
        ).status_code
        == 200
    )
    assert (
        api.client.post(
            f"/api/v1/vault/items/{item_id}/archive",
            headers=admin.auth,
            json={"reason": "Decommissioned"},
        ).status_code
        == 200
    )
    assert (
        api.client.post(
            f"/api/v1/vault/items/{item_id}/reveal",
            headers=emp.auth,
            json={"justification": "reveal archived item"},
        ).status_code
        == 409
    )

    # Non-human principal rejected by authorize(HUMAN_ONLY).
    ctx = api.client.app.state.ctx  # type: ignore[union-attr]
    ai_p = Principal(
        user_id=uuid.UUID(emp.user_id),
        tenant_id=uuid.UUID(admin.tenant_id),
        session_id=uuid.uuid4(),
        membership_id=uuid.UUID(emp_mid),
        kind="ai",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset({"vault.item.reveal"}),
        is_platform_admin=False,
        correlation_id="cid-ai",
    )
    with pytest.raises(Forbidden):
        service.reveal_item_secret(
            ctx, ai_p, uuid.UUID(item_id), justification="ai should never reveal"
        )

    # KEK rotation compatibility: v1 item decrypts under v2 provider, and rotation upgrades key_ref.
    p_v1 = EnvVaultKeyProvider(
        env="test", master_key="seed-1", active_ref="env:v1", kek_versions={"env:v1": "seed-1"}
    )
    p_v2 = EnvVaultKeyProvider(
        env="test",
        master_key="seed-2",
        active_ref="env:v2",
        kek_versions={"env:v1": "seed-1", "env:v2": "seed-2"},
    )
    admin_p = Principal(
        user_id=uuid.UUID(admin.user_id),
        tenant_id=uuid.UUID(admin.tenant_id),
        session_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind="human",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset({"vault.item.create", "vault.item.rotate", "vault.item.grant"}),
        is_platform_admin=False,
        correlation_id="cid-kek",
    )
    with databases.owner.connect() as c:
        emp_sid = c.execute(
            text("SELECT id FROM auth_session WHERE user_id = :u ORDER BY created_at DESC LIMIT 1"),
            {"u": uuid.UUID(emp.user_id)},
        ).scalar_one()
    emp_p = Principal(
        user_id=uuid.UUID(emp.user_id),
        tenant_id=uuid.UUID(admin.tenant_id),
        session_id=emp_sid,
        membership_id=uuid.UUID(emp_mid),
        kind="human",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset({"vault.item.reveal"}),
        is_platform_admin=False,
        correlation_id="cid-kek-emp",
    )
    created = service.create_item(
        ctx, admin_p, kind="secret_note", name="KEK Test", secret_value="v1-val", key_provider=p_v1
    )
    kid = uuid.UUID(created["id"])
    assert created["key_ref"] == "env:v1"
    grants.create_direct_grant(
        ctx, admin_p, kid, principal_id=emp_p.user_id, justification="kek test", ttl_hours=1
    )
    assert (
        service.reveal_item_secret(
            ctx, emp_p, kid, justification="decrypt v1 under v2", key_provider=p_v2
        )["secret"]
        == "v1-val"
    )
    rotated = service.rotate_item_secret(
        ctx, admin_p, kid, secret_value="v2-val", key_provider=p_v2
    )
    assert rotated["key_ref"] == "env:v2"
    with tenant_session(admin_p.tenant_id, ctx.engine, admin_p.user_id) as s:
        assert (
            s.execute(text("SELECT key_ref FROM vault_item WHERE id = :i"), {"i": kid}).scalar_one()
            == "env:v2"
        )


def test_vault_security_audit_fixes_and_edge_cases(api: Api, databases) -> None:  # type: ignore[no-untyped-def]
    plat = _make_platform_admin(api, databases, email="plat3@rooman.test")
    admin = api.signup("Vault Audit Org")
    emp_revealer = api.invite_and_accept(admin, ["employee"])
    emp_plain = api.invite_and_accept(admin, ["employee"])
    rev_mid = _membership_id(databases, emp_revealer.user_id, admin.tenant_id)
    plain_mid = _membership_id(databases, emp_plain.user_id, admin.tenant_id)

    assert (
        api.client.post(
            f"/api/v1/platform/tenants/{admin.tenant_id}/members/{rev_mid}/vault-revealer",
            headers=plat.auth,
            json={"justification": "Assign vault_revealer for audit tests"},
        ).status_code
        == 200
    )

    # Create 4 items to test item-scoped recovery + pagination.
    item_ids: list[str] = []
    for idx in range(4):
        r = api.client.post(
            "/api/v1/vault/items",
            headers=admin.auth,
            json={"kind": "api_key", "name": f"Item {idx}", "secret_value": f"secret-{idx}"},
        )
        assert r.status_code == 201
        item_ids.append(r.json()["id"])

    # A. Recovery grants: negative checks.
    assert (
        api.client.post(
            f"/api/v1/platform/tenants/{admin.tenant_id}/vault-recovery-grant",
            headers=admin.auth,
            json={
                "item_id": item_ids[0],
                "membership_id": rev_mid,
                "justification": "Non-platform admin must fail",
                "ttl_hours": 4,
            },
        ).status_code
        == 403
    )
    assert (
        api.client.post(
            f"/api/v1/platform/tenants/{admin.tenant_id}/vault-recovery-grant",
            headers=plat.auth,
            json={
                "item_id": item_ids[0],
                "membership_id": plain_mid,
                "justification": "Target lacks vault.item.reveal",
                "ttl_hours": 4,
            },
        ).status_code
        == 403
    )
    assert (
        api.client.post(
            f"/api/v1/platform/tenants/{admin.tenant_id}/vault-recovery-grant",
            headers=plat.auth,
            json={
                "item_id": item_ids[0],
                "membership_id": rev_mid,
                "justification": "TTL exceeds 4 hours",
                "ttl_hours": 5,
            },
        ).status_code
        == 422
    )
    assert (
        api.client.post(
            f"/api/v1/platform/tenants/{admin.tenant_id}/vault-recovery-grant",
            headers=plat.auth,
            json={
                "item_id": item_ids[0],
                "membership_id": rev_mid,
                "justification": "Valid recovery for item 0 only",
                "ttl_hours": 4,
            },
        ).status_code
        == 201
    )
    # Recovery grant for item 0 cannot reveal item 1.
    assert (
        api.client.post(
            f"/api/v1/vault/items/{item_ids[1]}/reveal",
            headers=emp_revealer.auth,
            json={"justification": "Cross-item reveal attempt"},
        ).status_code
        == 403
    )

    # B.1 Tampered ciphertext -> VaultCryptoError -> no reveal audit/access-log record persisted.
    with databases.owner.begin() as c:
        c.execute(
            text(
                "UPDATE vault_item SET ciphertext = decode('deadbeef' || repeat('00', 20), 'hex') WHERE id = :i"
            ),
            {"i": uuid.UUID(item_ids[0])},
        )
    ctx = api.client.app.state.ctx  # type: ignore[union-attr]
    with databases.owner.connect() as c:
        sid = c.execute(
            text("SELECT id FROM auth_session WHERE user_id = :u ORDER BY created_at DESC LIMIT 1"),
            {"u": uuid.UUID(emp_revealer.user_id)},
        ).scalar_one()
    rev_p = Principal(
        user_id=uuid.UUID(emp_revealer.user_id),
        tenant_id=uuid.UUID(admin.tenant_id),
        session_id=sid,
        membership_id=uuid.UUID(rev_mid),
        kind="human",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset({"vault.item.reveal", "vault.item.read_meta"}),
        is_platform_admin=False,
        correlation_id="cid-tamper",
    )
    with pytest.raises(VaultCryptoError):
        service.reveal_item_secret(
            ctx, rev_p, uuid.UUID(item_ids[0]), justification="tampered ciphertext check"
        )
    with databases.owner.connect() as c:
        assert (
            c.execute(
                text(
                    "SELECT count(*) FROM vault_access_log WHERE item_id = :i AND action = 'reveal'"
                ),
                {"i": uuid.UUID(item_ids[0])},
            ).scalar_one()
            == 0
        )

    # B.2 Revoked session between principal resolution and reveal_item_secret -> SessionInvalid.
    with databases.owner.begin() as c:
        c.execute(text("UPDATE auth_session SET revoked_at = now() WHERE id = :s"), {"s": sid})
    with pytest.raises(SessionInvalid):
        service.reveal_item_secret(
            ctx, rev_p, uuid.UUID(item_ids[1]), justification="revoked session check"
        )
    with databases.owner.begin() as c:
        c.execute(text("UPDATE auth_session SET revoked_at = NULL WHERE id = :s"), {"s": sid})

    # B.3 Concurrent archive_item and reveal_item_secret serialize cleanly on VaultItem lock.
    dg_conc = api.client.post(
        f"/api/v1/vault/items/{item_ids[2]}/grants",
        headers=admin.auth,
        json={
            "principal_id": emp_revealer.user_id,
            "justification": "Concurrency check",
            "ttl_hours": 1,
        },
    )
    assert dg_conc.status_code == 201
    admin_p = Principal(
        user_id=uuid.UUID(admin.user_id),
        tenant_id=uuid.UUID(admin.tenant_id),
        session_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind="human",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset({"vault.item.archive"}),
        is_platform_admin=False,
        correlation_id="cid-arch",
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        f_arch = pool.submit(
            service.archive_item, ctx, admin_p, uuid.UUID(item_ids[2]), reason="Race"
        )
        f_rev = pool.submit(
            service.reveal_item_secret,
            ctx,
            rev_p,
            uuid.UUID(item_ids[2]),
            justification="Concurrent reveal",
        )
        arch_res = f_arch.result()
        assert arch_res["status"] == "archived"
        try:
            rev_res = f_rev.result()
            assert rev_res["secret"] == "secret-2"
        except service.InvalidTransition:
            pass

    # C. Grant lifecycle: expired display, idempotent expire endpoint, and revoke-after-expiry.
    for g_idx in range(2):
        dg = api.client.post(
            f"/api/v1/vault/items/{item_ids[3]}/grants",
            headers=admin.auth,
            json={
                "principal_id": emp_revealer.user_id,
                "justification": f"Expire test {g_idx}",
                "ttl_hours": 1,
            },
        )
        assert dg.status_code == 201
    listed_grants = api.client.get(
        f"/api/v1/vault/items/{item_ids[3]}/grants", headers=admin.auth
    ).json()["items"]
    g_expire_id, g_revoke_id = listed_grants[0]["id"], listed_grants[1]["id"]
    with databases.owner.begin() as c:
        c.execute(
            text(
                "UPDATE vault_grant SET expires_at = now() - interval '10 minutes' WHERE item_id = :i"
            ),
            {"i": uuid.UUID(item_ids[3])},
        )

    # Read must show expired, never active.
    after_exp_list = api.client.get(
        f"/api/v1/vault/items/{item_ids[3]}/grants", headers=admin.auth
    ).json()["items"]
    assert all(g["status"] == "expired" for g in after_exp_list)

    # Explicit expire endpoint is idempotent (records grant_expired once).
    assert (
        api.client.post(
            f"/api/v1/vault/grants/{g_expire_id}/expire", headers=admin.auth
        ).status_code
        == 200
    )
    assert (
        api.client.post(
            f"/api/v1/vault/grants/{g_expire_id}/expire", headers=admin.auth
        ).status_code
        == 200
    )
    # Revoke after expiry transitions to expired (409) and never records grant_revoked.
    assert (
        api.client.post(
            f"/api/v1/vault/grants/{g_revoke_id}/revoke",
            headers=admin.auth,
            json={"reason": "late revoke"},
        ).status_code
        == 409
    )
    with databases.owner.connect() as c:
        exp_logs = c.execute(
            text(
                "SELECT count(*) FROM vault_access_log WHERE item_id = :i AND action = 'grant_expired'"
            ),
            {"i": uuid.UUID(item_ids[3])},
        ).scalar_one()
        rvk_logs = c.execute(
            text(
                "SELECT count(*) FROM vault_access_log WHERE item_id = :i AND action = 'grant_revoked'"
            ),
            {"i": uuid.UUID(item_ids[3])},
        ).scalar_one()
    assert exp_logs == 2
    assert rvk_logs == 0

    # E. deny_grant & pagination tests across items, grants, and access-log.
    req_deny = api.client.post(
        f"/api/v1/vault/items/{item_ids[3]}/access-requests",
        headers=emp_revealer.auth,
        json={"justification": "Access request to be denied", "ttl_hours": 2},
    )
    assert req_deny.status_code == 201
    deny_gid = req_deny.json()["id"]
    denied = api.client.post(
        f"/api/v1/vault/grants/{deny_gid}/deny",
        headers=admin.auth,
        json={"reason": "Not required for current sprint"},
    )
    assert denied.status_code == 200 and denied.json()["status"] == "denied"

    for path in (
        "/api/v1/vault/items",
        f"/api/v1/vault/items/{item_ids[3]}/grants",
        f"/api/v1/vault/items/{item_ids[3]}/access-log",
    ):
        p1 = api.client.get(f"{path}?limit=2&offset=0", headers=admin.auth)
        p2 = api.client.get(f"{path}?limit=2&offset=2", headers=admin.auth)
        assert p1.status_code == 200 and len(p1.json()["items"]) == 2
        assert p2.status_code == 200 and len(p2.json()["items"]) >= 1
        ids1 = {x["id"] for x in p1.json()["items"]}
        ids2 = {x["id"] for x in p2.json()["items"]}
        assert ids1.isdisjoint(ids2)
        assert api.client.get(f"{path}?limit=200&offset=0", headers=admin.auth).status_code == 200
        for bad_qs in ("limit=0", "limit=201", "offset=-1"):
            assert api.client.get(f"{path}?{bad_qs}", headers=admin.auth).status_code == 422

    # D. Platform Admin revokes vault_revealer; Tenant Admin denied; unrelated roles preserved; idempotent.
    assert (
        api.client.delete(
            f"/api/v1/platform/tenants/{admin.tenant_id}/members/{rev_mid}/vault-revealer",
            headers=admin.auth,
            params={"reason": "Tenant admin cannot revoke vault_revealer"},
        ).status_code
        == 403
    )
    del1 = api.client.delete(
        f"/api/v1/platform/tenants/{admin.tenant_id}/members/{rev_mid}/vault-revealer",
        headers=plat.auth,
        params={"reason": "Rotation offboarding of vault revealer"},
    )
    assert del1.status_code == 200 and del1.json()["removed"] is True
    del2 = api.client.delete(
        f"/api/v1/platform/tenants/{admin.tenant_id}/members/{rev_mid}/vault-revealer",
        headers=plat.auth,
        params={"reason": "Idempotent repeat revocation"},
    )
    assert del2.status_code == 200 and del2.json()["removed"] is False

    # Unrelated role ('employee') preserved on rev_mid, while vault.item.reveal is gone (403).
    members = api.client.get("/api/v1/members", headers=admin.auth).json()["items"]
    rev_member = next(m for m in members if m["membership_id"] == rev_mid)
    assert rev_member["roles"] == ["employee"]
    assert (
        api.client.post(
            f"/api/v1/vault/items/{item_ids[3]}/reveal",
            headers=emp_revealer.auth,
            json={"justification": "role revoked should fail 403"},
        ).status_code
        == 403
    )
