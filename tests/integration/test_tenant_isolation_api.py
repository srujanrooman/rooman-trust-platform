"""Cross-tenant, token-tampering and database-level isolation tests (SEC-01..SEC-06).

Principle for Step 13: tenant isolation is proven here BEFORE any business module is built.
"""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from trust.platform.authorization.catalogue import PERMISSIONS, ROLES
from trust.shared.db import tenant_session, unscoped_session, user_session

from tests.integration.conftest import ROOMAN_AUDIENCE, ROOMAN_ISSUER

pytestmark = pytest.mark.integration


# ------------------------------------------------------------------ API cross-tenant


def test_member_lists_never_cross_tenants(api) -> None:  # type: ignore[no-untyped-def]
    a, b = api.signup("Org A"), api.signup("Org B")
    ea = {
        m["email"]
        for m in api.client.get("/api/v1/members", headers=a.auth).json()["items"]
    }
    eb = {
        m["email"]
        for m in api.client.get("/api/v1/members", headers=b.auth).json()["items"]
    }
    assert ea == {a.email} and eb == {b.email}


def test_other_tenants_membership_is_not_reachable(api) -> None:  # type: ignore[no-untyped-def]
    a, b = api.signup("Org A"), api.signup("Org B")
    b_member = api.client.get("/api/v1/members", headers=b.auth).json()["items"][0]
    mid = b_member["membership_id"]
    r1 = api.client.put(
        f"/api/v1/members/{mid}/roles", headers=a.auth, json={"role_keys": ["employee"]}
    )
    r2 = api.client.put(
        f"/api/v1/members/{mid}/status", headers=a.auth, json={"status": "suspended"}
    )
    assert (
        r1.status_code == r2.status_code == 404
    )  # indistinguishable from "does not exist"
    # B is untouched.
    after = api.client.get("/api/v1/members", headers=b.auth).json()["items"][0]
    assert after["status"] == "active" and after["roles"] == ["tenant_admin"]


def test_other_tenants_invitation_is_not_reachable(api) -> None:  # type: ignore[no-untyped-def]
    a, b = api.signup("Org A"), api.signup("Org B")
    inv = api.client.post(
        "/api/v1/invitations",
        headers=b.auth,
        json={"email": "someone@example.com", "role_keys": ["employee"]},
    ).json()
    assert (
        api.client.delete(
            f"/api/v1/invitations/{inv['id']}", headers=a.auth
        ).status_code
        == 404
    )
    assert api.client.get("/api/v1/invitations", headers=a.auth).json()["items"] == []


def test_audit_events_are_tenant_scoped(api) -> None:  # type: ignore[no-untyped-def]
    a, b = api.signup("Org A"), api.signup("Org B")
    api.invite_and_accept(b, ["employee"])
    a_events = api.client.get("/api/v1/audit-events?limit=200", headers=a.auth).json()[
        "items"
    ]
    assert all(e["action"] != "invitation.created" for e in a_events)


def test_forged_tenant_header_is_ignored(api) -> None:  # type: ignore[no-untyped-def]
    a, b = api.signup("Org A"), api.signup("Org B")
    r = api.client.get(
        "/api/v1/members",
        headers={**a.auth, "X-Tenant-Id": b.tenant_id, "X-Tenant": b.tenant_id},
    )
    assert {m["email"] for m in r.json()["items"]} == {a.email}


def test_invitation_token_for_other_tenant_prefix_is_rejected(api) -> None:  # type: ignore[no-untyped-def]
    a, b = api.signup("Org A"), api.signup("Org B")
    email = "target@example.com"
    api.client.post(
        "/api/v1/invitations",
        headers=a.auth,
        json={"email": email, "role_keys": ["employee"]},
    )
    secret = api.last_link_token(email).split(".", 1)[1]
    forged = f"{b.tenant_id}.{secret}"  # right secret, wrong tenant
    r = api.new_client().post(
        "/api/v1/invitations/accept",
        json={
            "token": forged,
            "display_name": "X",
            "password": "correct-horse-battery-42",
        },
    )
    assert r.status_code == 422


# ----------------------------------------------------------------- token tampering


def _forge(api, **claims):  # type: ignore[no-untyped-def]
    """Valid-looking token signed with a key the server does not trust."""
    from cryptography.hazmat.primitives.asymmetric import ec

    base = {
        "iss": "rooman-trust",
        "aud": "rooman-trust-api",
        "sub": str(uuid.uuid4()),
        "tid": str(uuid.uuid4()),
        "sid": str(uuid.uuid4()),
        "jti": "x",
        "iat": int(time.time()),
        "exp": int(time.time()) + 600,
    }
    base.update(claims)
    return jwt.encode(base, ec.generate_private_key(ec.SECP256R1()), algorithm="ES256")


def _get(api, token):  # type: ignore[no-untyped-def]
    return api.client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}
    )


def test_token_signed_by_unknown_key_rejected(api) -> None:  # type: ignore[no-untyped-def]
    assert _get(api, _forge(api)).status_code == 401


def test_alg_none_token_rejected(api) -> None:  # type: ignore[no-untyped-def]
    a = api.signup()
    claims = jwt.decode(a.token, options={"verify_signature": False})
    none_token = jwt.encode(claims, key=None, algorithm="none")
    assert _get(api, none_token).status_code == 401


def test_hs256_token_signed_with_public_key_rejected(api) -> None:  # type: ignore[no-untyped-def]
    import base64
    import hashlib
    import hmac
    import json as _json

    def b64(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    a = api.signup()
    claims = jwt.decode(a.token, options={"verify_signature": False})
    jwks = api.client.get("/.well-known/jwks.json").json()["keys"][0]
    # Classic algorithm-confusion attempt, hand-built because PyJWT refuses to sign it:
    # HMAC keyed with the public key material.
    signing_input = (
        b64(_json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
        + "."
        + b64(_json.dumps(claims).encode())
    )
    sig = hmac.new(
        _json.dumps(jwks).encode(), signing_input.encode(), hashlib.sha256
    ).digest()
    assert _get(api, f"{signing_input}.{b64(sig)}").status_code == 401


def test_tampered_payload_rejected(api) -> None:  # type: ignore[no-untyped-def]
    import base64
    import json as _json

    a, b = api.signup("Org A"), api.signup("Org B")
    head, payload, sig = a.token.split(".")
    claims = _json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    claims["tid"] = b.tenant_id  # try to jump into tenant B
    forged = (
        base64.urlsafe_b64encode(_json.dumps(claims).encode()).rstrip(b"=").decode()
    )
    assert _get(api, f"{head}.{forged}.{sig}").status_code == 401


@pytest.mark.parametrize(
    "override",
    [{"exp": int(time.time()) - 10}, {"aud": "someone-else"}, {"iss": "evil"}],
)
def test_expired_or_wrong_audience_or_issuer_rejected(api, override) -> None:  # type: ignore[no-untyped-def]
    assert _get(api, _forge(api, **override)).status_code == 401


def test_missing_or_malformed_authorization_rejected(api) -> None:  # type: ignore[no-untyped-def]
    assert api.client.get("/api/v1/members").status_code == 401
    assert (
        api.client.get(
            "/api/v1/members", headers={"Authorization": "Basic abc"}
        ).status_code
        == 401
    )
    assert _get(api, "not-a-jwt").status_code == 401


def test_jwks_exposes_public_key_only(api) -> None:  # type: ignore[no-untyped-def]
    key = api.client.get("/.well-known/jwks.json").json()["keys"][0]
    assert key["kty"] == "EC" and "d" not in key


# ------------------------------------------------------------- database-level (RLS)


def _count(session, table: str) -> int:  # type: ignore[no-untyped-def]
    return int(session.execute(text(f"SELECT count(*) FROM {table}")).scalar_one())


def test_rls_membership_scoped_by_tenant_and_empty_without_context(
    api, databases
) -> None:  # type: ignore[no-untyped-def]
    a, b = api.signup("Org A"), api.signup("Org B")
    with tenant_session(uuid.UUID(a.tenant_id), databases.app) as s:
        assert _count(s, "membership") == 1
        assert _count(s, "invitation") == 0
    with unscoped_session(databases.app) as s:
        assert _count(s, "membership") == 0
        assert _count(s, "membership_role") == 0
        assert _count(s, "audit_event") == 0
    assert b


def test_user_session_sees_only_own_memberships_and_cannot_write(
    api, databases
) -> None:  # type: ignore[no-untyped-def]
    a, b = api.signup("Org A"), api.signup("Org B")
    with user_session(uuid.UUID(a.user_id), databases.app) as s:
        rows = s.execute(text("SELECT tenant_id::text FROM membership")).scalars().all()
        assert rows == [a.tenant_id]
    # self_select is SELECT-only: no insert path exists through it.
    with (
        pytest.raises(DBAPIError),
        user_session(uuid.UUID(a.user_id), databases.app) as s,
    ):
        s.execute(
            text("INSERT INTO membership (tenant_id, user_id) VALUES (:t, :u)"),
            {"t": b.tenant_id, "u": a.user_id},
        )


def test_cross_tenant_writes_blocked_by_rls(api, databases) -> None:  # type: ignore[no-untyped-def]
    a, b = api.signup("Org A"), api.signup("Org B")
    with (
        pytest.raises(DBAPIError),
        tenant_session(uuid.UUID(a.tenant_id), databases.app) as s,
    ):
        s.execute(
            text(
                "INSERT INTO invitation (tenant_id, email, role_keys, token_hash, invited_by,"
                " expires_at) VALUES (:t, 'x@example.com', ARRAY['employee'], 'h', :u, now())"
            ),
            {"t": b.tenant_id, "u": a.user_id},
        )


def test_membership_role_cannot_point_at_other_tenants_membership(
    api, databases
) -> None:  # type: ignore[no-untyped-def]
    a, b = api.signup("Org A"), api.signup("Org B")
    with databases.owner.connect() as c:
        b_member = c.execute(
            text("SELECT id FROM membership WHERE tenant_id = :t"), {"t": b.tenant_id}
        ).scalar_one()
        role = c.execute(
            text("SELECT id FROM role WHERE key = 'employee'")
        ).scalar_one()
    with (
        pytest.raises(DBAPIError),
        tenant_session(uuid.UUID(a.tenant_id), databases.app) as s,
    ):
        s.execute(
            text(
                "INSERT INTO membership_role (membership_id, role_id, tenant_id)"
                " VALUES (:m, :r, :t)"
            ),
            {"m": b_member, "r": role, "t": a.tenant_id},
        )


def test_runtime_role_cannot_modify_audit_or_catalogue(api, databases) -> None:  # type: ignore[no-untyped-def]
    a = api.signup("Org A")
    for stmt in (
        "UPDATE audit_event SET outcome='x'",
        "DELETE FROM audit_event",
        "UPDATE permission SET description='x'",
        "DELETE FROM role_permission",
        "UPDATE platform_audit_event SET outcome='x'",
    ):
        with (
            pytest.raises(DBAPIError),
            tenant_session(uuid.UUID(a.tenant_id), databases.app) as s,
        ):
            s.execute(text(stmt))


def test_secrets_are_stored_hashed_only(api, databases) -> None:  # type: ignore[no-untyped-def]
    email, pw = api.register()
    browser = api.new_client()
    api.login(email, pw, browser)
    cookie = browser.cookies.get("trust_refresh")
    secret = cookie.split(".", 1)[1]
    with databases.owner.connect() as c:
        h = c.execute(
            text("SELECT password_hash FROM app_user WHERE email = :e"), {"e": email}
        ).scalar_one()
        hashes = (
            c.execute(text("SELECT refresh_hash FROM auth_session")).scalars().all()
        )
    assert h.startswith("$argon2id$") and pw not in h
    assert secret not in hashes and all(len(x) == 64 for x in hashes)


def test_seeded_catalogue_matches_code(databases) -> None:  # type: ignore[no-untyped-def]
    with databases.owner.connect() as c:
        perms = set(c.execute(text("SELECT key FROM permission")).scalars())
        assert perms == set(PERMISSIONS)
        for key, (_, expected) in ROLES.items():
            got = set(
                c.execute(
                    text(
                        "SELECT rp.permission_key FROM role_permission rp"
                        " JOIN role r ON r.id = rp.role_id WHERE r.key = :k AND r.tenant_id IS NULL"
                    ),
                    {"k": key},
                ).scalars()
            )
            assert got == set(expected), key


# ---------------------------------------------------------- suspension / lifecycle


def test_suspended_member_loses_access_immediately(api) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup("Suspend Org")
    member = api.invite_and_accept(admin, ["employee"])
    assert api.client.get("/api/v1/auth/me", headers=member.auth).status_code == 200
    mid = next(
        m["membership_id"]
        for m in api.client.get("/api/v1/members", headers=admin.auth).json()["items"]
        if m["email"] == member.email
    )
    r = api.client.put(
        f"/api/v1/members/{mid}/status",
        headers=admin.auth,
        json={"status": "suspended"},
    )
    assert r.status_code == 200
    assert api.client.get("/api/v1/auth/me", headers=member.auth).status_code in (
        401,
        403,
    )
    assert api.login(member.email).status_code == 403  # no active organization
    # Reactivation restores the ability to sign in.
    api.client.put(
        f"/api/v1/members/{mid}/status", headers=admin.auth, json={"status": "active"}
    )
    assert api.login(member.email).status_code == 200


def test_admin_cannot_suspend_self_or_remove_last_admin(api) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup("Last Admin Org")
    me = api.client.get("/api/v1/members", headers=admin.auth).json()["items"][0]
    mid = me["membership_id"]
    r = api.client.put(
        f"/api/v1/members/{mid}/status",
        headers=admin.auth,
        json={"status": "suspended"},
    )
    assert r.status_code == 409
    r = api.client.put(
        f"/api/v1/members/{mid}/roles",
        headers=admin.auth,
        json={"role_keys": ["employee"]},
    )
    assert r.status_code == 409 and r.json()["code"] == "LAST_ADMIN"


def test_role_change_takes_effect_on_existing_token(api) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup("Role Org")
    member = api.invite_and_accept(admin, ["procurement_manager"])
    assert api.client.get("/api/v1/members", headers=member.auth).status_code == 200
    mid = next(
        m["membership_id"]
        for m in api.client.get("/api/v1/members", headers=admin.auth).json()["items"]
        if m["email"] == member.email
    )
    api.client.put(
        f"/api/v1/members/{mid}/roles",
        headers=admin.auth,
        json={"role_keys": ["employee"]},
    )
    # Same access token, no re-login: permissions are read per request.
    assert api.client.get("/api/v1/members", headers=member.auth).status_code == 403


def test_denials_are_audited(api) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup("Denial Org")
    member = api.invite_and_accept(admin, ["employee"])
    assert api.client.get("/api/v1/members", headers=member.auth).status_code == 403
    events = api.client.get(
        "/api/v1/audit-events?action=authz.denied", headers=admin.auth
    ).json()["items"]
    assert events and events[0]["metadata"]["permission"] == "user.read"


# ------------------------------------------------------------- role x permission matrix

_ENDPOINTS = {
    "user.read": ("GET", "/api/v1/members"),
    "role.read": ("GET", "/api/v1/roles"),
    "audit.read": ("GET", "/api/v1/audit-events"),
    "user.invite": (
        "GET",
        "/api/v1/invitations",
    ),  # GET needs user.read; POST needs invite
}


# external_vendor is bound to a vendor record; vault_revealer & compliance_officer are Platform-Admin-provisioned.
@pytest.mark.parametrize(
    "role",
    sorted(set(ROLES) - {"external_vendor", "vault_revealer", "compliance_officer"}),
)
def test_role_permission_matrix_enforced_by_api(api, role) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup(f"Matrix {role}")
    acct = admin if role == "tenant_admin" else api.invite_and_accept(admin, [role])
    perms = set(ROLES[role][1])
    for perm in ("user.read", "role.read", "audit.read"):
        method, url = _ENDPOINTS[perm]
        got = api.client.request(method, url, headers=acct.auth).status_code
        assert (got == 200) == (perm in perms), (role, perm, got)
    r = api.client.post(
        "/api/v1/invitations",
        headers=acct.auth,
        json={
            "email": f"x-{uuid.uuid4().hex[:6]}@example.com",
            "role_keys": ["employee"],
        },
    )
    assert (r.status_code == 201) == ("user.invite" in perms), (role, r.status_code)


def test_compliance_officer_requires_platform_admin_provisioning(
    api, databases
) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup("CO Provisioning Org")
    emp = api.invite_and_accept(admin, ["auditor"])

    # tenant_admin cannot invite compliance_officer (exceeds tenant_admin permissions)
    r_inv = api.client.post(
        "/api/v1/invitations",
        headers=admin.auth,
        json={"email": "co@example.com", "role_keys": ["compliance_officer"]},
    )
    assert r_inv.status_code == 403

    with databases.owner.connect() as c:
        mid = c.execute(
            text("SELECT id FROM membership WHERE user_id = :u AND tenant_id = :t"),
            {"u": uuid.UUID(emp.user_id), "t": uuid.UUID(admin.tenant_id)},
        ).scalar_one()

    # Non-platform-admin (tenant_admin / auditor) cannot call platform assign or revoke
    assert (
        api.client.post(
            f"/api/v1/platform/tenants/{admin.tenant_id}/members/{mid}/compliance-officer",
            headers=admin.auth,
            json={"justification": "Non-platform admin must be denied"},
        ).status_code
        == 403
    )
    assert (
        api.client.delete(
            f"/api/v1/platform/tenants/{admin.tenant_id}/members/{mid}/compliance-officer",
            headers=emp.auth,
            params={"reason": "Non-platform admin must be denied"},
        ).status_code
        == 403
    )

    plat = api.signup("Plat CO Admin")
    with databases.owner.begin() as c:
        c.execute(
            text("UPDATE app_user SET is_platform_admin = true WHERE id = :u"),
            {"u": uuid.UUID(plat.user_id)},
        )

    # Insufficient justification -> 422
    assert (
        api.client.post(
            f"/api/v1/platform/tenants/{admin.tenant_id}/members/{mid}/compliance-officer",
            headers=plat.auth,
            json={"justification": "short"},
        ).status_code
        == 422
    )
    assert (
        api.client.delete(
            f"/api/v1/platform/tenants/{admin.tenant_id}/members/{mid}/compliance-officer",
            headers=plat.auth,
            params={"reason": "short"},
        ).status_code
        == 422
    )

    # Human-only gate: service-kind principal cannot assign or revoke
    from types import SimpleNamespace

    from fastapi import HTTPException
    from trust.platform.administration.router import (
        PrivilegedRoleAssignIn,
        assign_compliance_officer,
        revoke_compliance_officer,
    )
    from trust.platform.authorization.policy import Principal
    from trust.shared.errors import Forbidden

    non_human_plat = Principal(
        user_id=uuid.UUID(plat.user_id),
        tenant_id=uuid.UUID(plat.tenant_id),
        session_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind="service",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset(),
        is_platform_admin=True,
        correlation_id="cid-non-human",
    )
    dummy_req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(ctx=None)))
    with pytest.raises((Forbidden, HTTPException)):
        assign_compliance_officer(
            uuid.UUID(admin.tenant_id),
            mid,
            PrivilegedRoleAssignIn(justification="Service account cannot assign"),
            dummy_req,  # type: ignore[arg-type]
            non_human_plat,
        )
    with pytest.raises((Forbidden, HTTPException)):
        revoke_compliance_officer(
            uuid.UUID(admin.tenant_id),
            mid,
            dummy_req,  # type: ignore[arg-type]
            reason="Service account cannot revoke",
            p=non_human_plat,
        )

    # External vendor membership cannot be assigned compliance_officer -> 403
    ext_email = f"ext-co-{uuid.uuid4().hex[:6]}@example.com"
    vr = api.client.post(
        "/api/v1/vendors",
        headers=admin.auth,
        json={
            "legal_name": "CO Test Vendor",
            "category": "IT",
            "country": "in",
            "contact_name": "V",
            "contact_email": ext_email,
        },
    )
    assert vr.status_code == 201
    vid = vr.json()["id"]
    assert (
        api.client.post(f"/api/v1/vendors/{vid}/invite", headers=admin.auth).status_code
        == 200
    )
    vc = api.new_client()
    vacc = vc.post(
        "/api/v1/invitations/accept",
        json={
            "token": api.last_link_token(ext_email),
            "display_name": "V",
            "password": "correct-horse-battery-42",
        },
    )
    assert vacc.status_code == 200
    with databases.owner.connect() as c:
        ext_mid = c.execute(
            text(
                "SELECT m.id FROM membership m JOIN app_user u ON u.id = m.user_id"
                " WHERE u.email = :e AND m.tenant_id = :t"
            ),
            {"e": ext_email, "t": uuid.UUID(admin.tenant_id)},
        ).scalar_one()
    assert (
        api.client.post(
            f"/api/v1/platform/tenants/{admin.tenant_id}/members/{ext_mid}/compliance-officer",
            headers=plat.auth,
            json={
                "justification": "External vendor must never become compliance officer"
            },
        ).status_code
        == 403
    )

    # Assign & repeat-assign (idempotent), preserving existing auditor role
    r_assign1 = api.client.post(
        f"/api/v1/platform/tenants/{admin.tenant_id}/members/{mid}/compliance-officer",
        headers=plat.auth,
        json={"justification": "Appoint compliance officer for tenant"},
    )
    assert r_assign1.status_code == 200 and r_assign1.json()["assigned"] is True
    r_assign2 = api.client.post(
        f"/api/v1/platform/tenants/{admin.tenant_id}/members/{mid}/compliance-officer",
        headers=plat.auth,
        json={"justification": "Idempotent repeat assignment check"},
    )
    assert r_assign2.status_code == 200 and r_assign2.json()["assigned"] is True

    assert (
        api.client.post(
            "/api/v1/privacy/legal-holds",
            headers=emp.auth,
            json={
                "hold_code": "CO-PROV-1",
                "scope_module": "vendors",
                "reason_code": "LITIGATION",
                "reason": "Provisioned CO can place holds",
            },
        ).status_code
        == 201
    )

    # Revoke & repeat-revoke (idempotent), preserving existing auditor role (privacy.read)
    r_rev1 = api.client.delete(
        f"/api/v1/platform/tenants/{admin.tenant_id}/members/{mid}/compliance-officer",
        headers=plat.auth,
        params={"reason": "Rotation of designated compliance officer"},
    )
    assert r_rev1.status_code == 200 and r_rev1.json()["removed"] is True
    r_rev2 = api.client.delete(
        f"/api/v1/platform/tenants/{admin.tenant_id}/members/{mid}/compliance-officer",
        headers=plat.auth,
        params={"reason": "Idempotent repeat revocation check"},
    )
    assert r_rev2.status_code == 200 and r_rev2.json()["removed"] is False

    # Write permission revoked, but auditor read permission (privacy.read) preserved
    assert (
        api.client.post(
            "/api/v1/privacy/legal-holds",
            headers=emp.auth,
            json={
                "hold_code": "CO-PROV-2",
                "scope_module": "vendors",
                "reason_code": "LITIGATION",
                "reason": "Revoked CO is denied",
            },
        ).status_code
        == 403
    )
    assert (
        api.client.get("/api/v1/privacy/legal-holds", headers=emp.auth).status_code
        == 200
    )

    # Audit events recorded for both assignment and revocation
    with databases.owner.connect() as c:
        actions = {
            row[0]
            for row in c.execute(
                text(
                    "SELECT action FROM audit_event WHERE tenant_id = :t"
                    " AND action IN ('platform.compliance_officer_assigned', 'platform.compliance_officer_revoked')"
                ),
                {"t": uuid.UUID(admin.tenant_id)},
            ).all()
        }
        assert actions == {
            "platform.compliance_officer_assigned",
            "platform.compliance_officer_revoked",
        }


def test_unknown_role_rejected_on_invite(api) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup("Unknown Role Org")
    r = api.client.post(
        "/api/v1/invitations",
        headers=admin.auth,
        json={"email": "a@example.com", "role_keys": ["super_admin"]},
    )
    assert r.status_code == 422


# ------------------------------------------------------------------- invitations


def _invite(api, admin, email="inv@example.com", roles=("employee",)):  # type: ignore[no-untyped-def]
    r = api.client.post(
        "/api/v1/invitations",
        headers=admin.auth,
        json={"email": email, "role_keys": list(roles)},
    )
    assert r.status_code == 201, r.text
    return r.json(), api.last_link_token(email)


def _accept(api, token, **body):  # type: ignore[no-untyped-def]
    return api.new_client().post(
        "/api/v1/invitations/accept", json={"token": token, **body}
    )


def test_invitation_single_use(api) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup("Single Use Org")
    _, token = _invite(api, admin)
    ok = _accept(api, token, display_name="N", password="correct-horse-battery-42")
    assert ok.status_code == 200
    again = _accept(api, token, display_name="N", password="correct-horse-battery-42")
    assert again.status_code == 422


def test_invitation_expiry_and_revocation(api, databases) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup("Expiry Org")
    inv, token = _invite(api, admin, "exp@example.com")
    with databases.owner.begin() as c:
        c.execute(
            text("UPDATE invitation SET expires_at = :t WHERE id = :i"),
            {"t": datetime.now(UTC) - timedelta(minutes=1), "i": inv["id"]},
        )
    assert _accept(api, token, password="correct-horse-battery-42").status_code == 422

    inv2, token2 = _invite(api, admin, "rev@example.com")
    assert (
        api.client.delete(
            f"/api/v1/invitations/{inv2['id']}", headers=admin.auth
        ).status_code
        == 204
    )
    assert _accept(api, token2, password="correct-horse-battery-42").status_code == 422


def test_existing_user_must_prove_identity_to_accept(api) -> None:  # type: ignore[no-untyped-def]
    other = api.signup("Other Org")  # existing account
    admin = api.signup("Joiner Org")
    _, token = _invite(api, admin, other.email)
    bad = _accept(api, token, password="not-their-password-1")
    assert bad.status_code == 403
    good = _accept(api, token, password=other.password)
    assert good.status_code == 200
    orgs = good.json()["organizations"]
    assert (
        len(orgs) == 2
    )  # same person, two organizations, separate sessions per tenant


def test_invitation_needs_exactly_one_credential(api) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup("Cred Org")
    _, token = _invite(api, admin, "c@example.com")
    assert _accept(api, token).status_code == 422
    assert (
        _accept(
            api, token, password="correct-horse-battery-42", id_token="x" * 20
        ).status_code
        == 422
    )


def test_switch_tenant_requires_membership_and_changes_scope(api) -> None:  # type: ignore[no-untyped-def]
    other = api.signup("Home Org")
    admin = api.signup("Guest Org")
    _, token = _invite(api, admin, other.email, roles=("employee",))
    _accept(api, token, password=other.password)
    me = api.client.get("/api/v1/auth/me", headers=other.auth).json()
    assert me["tenant"]["name"] == "Home Org"
    r = api.client.post(
        "/api/v1/auth/switch-tenant",
        headers=other.auth,
        json={"tenant_id": admin.tenant_id},
    )
    assert r.status_code == 200
    new = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert (
        api.client.get("/api/v1/auth/me", headers=new).json()["tenant"]["name"]
        == "Guest Org"
    )
    # Old-scope token is revoked by the switch; and a stranger's tenant is refused.
    assert api.client.get("/api/v1/auth/me", headers=other.auth).status_code == 401
    stranger = api.signup("Stranger Org")
    r = api.client.post(
        "/api/v1/auth/switch-tenant",
        headers=new,
        json={"tenant_id": stranger.tenant_id},
    )
    assert r.status_code == 403


# ------------------------------------------------------------------- federation


def test_federated_login_requires_prior_link(api) -> None:  # type: ignore[no-untyped-def]
    email, _ = api.register()
    tok = api.rooman_id_token("rooman-sub-1", email)
    r = api.client.post("/api/v1/auth/oidc/exchange", json={"id_token": tok})
    assert r.status_code == 401  # no JIT / email-based auto-linking


def test_federated_invitation_then_login(api) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup("Rooman Org")
    email = f"fed-{uuid.uuid4().hex[:6]}@example.com"
    _, token = _invite(api, admin, email)
    sub = f"rooman-{uuid.uuid4().hex[:8]}"
    ok = _accept(api, token, id_token=api.rooman_id_token(sub, email))
    assert ok.status_code == 200
    r = api.client.post(
        "/api/v1/auth/oidc/exchange", json={"id_token": api.rooman_id_token(sub, email)}
    )
    assert r.status_code == 200 and r.json()["tenant_id"] == admin.tenant_id
    # Federated user has no local password: password login must not work.
    assert api.login(email, "anything-at-all-1234").status_code == 401


def test_federated_invitation_email_mismatch_rejected(api) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup("Mismatch Org")
    email = f"fed-{uuid.uuid4().hex[:6]}@example.com"
    _, token = _invite(api, admin, email)
    r = _accept(
        api, token, id_token=api.rooman_id_token("sub-x", "someone-else@example.com")
    )
    assert r.status_code == 403
    r = _accept(
        api, token, id_token=api.rooman_id_token("sub-x", email, email_verified=False)
    )
    assert r.status_code == 403


def _linked(api):  # type: ignore[no-untyped-def]
    admin = api.signup("Fed Org")
    email = f"fed-{uuid.uuid4().hex[:6]}@example.com"
    _, token = _invite(api, admin, email)
    sub = f"rooman-{uuid.uuid4().hex[:8]}"
    assert (
        _accept(api, token, id_token=api.rooman_id_token(sub, email)).status_code == 200
    )
    return sub, email


@pytest.mark.parametrize(
    "override",
    [
        {"iss": "https://evil.example"},
        {"aud": "another-client"},
        {"exp": int(time.time()) - 60},
    ],
)
def test_federated_rejects_bad_claims(api, override) -> None:  # type: ignore[no-untyped-def]
    sub, email = _linked(api)
    tok = api.rooman_id_token(sub, email, **override)
    assert (
        api.client.post(
            "/api/v1/auth/oidc/exchange", json={"id_token": tok}
        ).status_code
        == 401
    )


def test_federated_rejects_wrong_signature_none_and_hs256(api) -> None:  # type: ignore[no-untyped-def]
    from cryptography.hazmat.primitives.asymmetric import ec

    sub, email = _linked(api)
    claims = {
        "iss": ROOMAN_ISSUER,
        "aud": ROOMAN_AUDIENCE,
        "sub": sub,
        "email": email,
        "iat": int(time.time()),
        "exp": int(time.time()) + 300,
    }
    attackers = [
        jwt.encode(claims, ec.generate_private_key(ec.SECP256R1()), algorithm="ES256"),
        jwt.encode(claims, key=None, algorithm="none"),
        jwt.encode(claims, "shared-secret-guess-1234567890abcdef", algorithm="HS256"),
        "garbage-not-a-jwt",
    ]
    for tok in attackers:
        r = api.client.post("/api/v1/auth/oidc/exchange", json={"id_token": tok})
        assert r.status_code == 401, tok[:20]


# ----------------------------------------------------------------- platform admin


def _make_platform_admin(api, databases):  # type: ignore[no-untyped-def]
    acct = api.signup("Platform Ops")
    with databases.owner.begin() as c:
        c.execute(
            text("UPDATE app_user SET is_platform_admin = true WHERE id = :i"),
            {"i": acct.user_id},
        )
    return acct


def test_only_platform_admin_can_manage_tenants(api, databases) -> None:  # type: ignore[no-untyped-def]
    tenant_admin = api.signup("Regular Org")
    assert (
        api.client.get(
            "/api/v1/platform/tenants", headers=tenant_admin.auth
        ).status_code
        == 403
    )
    assert api.client.get("/api/v1/platform/tenants").status_code == 401
    pa = _make_platform_admin(api, databases)
    r = api.client.get("/api/v1/platform/tenants", headers=pa.auth)
    assert r.status_code == 200
    assert tenant_admin.tenant_id in {t["id"] for t in r.json()["items"]}


def test_platform_admin_cannot_read_other_tenants_data(api, databases) -> None:  # type: ignore[no-untyped-def]
    victim = api.signup("Victim Org")
    pa = _make_platform_admin(api, databases)
    members = api.client.get("/api/v1/members", headers=pa.auth).json()["items"]
    assert victim.email not in {
        m["email"] for m in members
    }  # sees only their own tenant
    assert (
        api.client.put(
            f"/api/v1/members/{uuid.uuid4()}/status",
            headers=pa.auth,
            json={"status": "suspended"},
        ).status_code
        == 404
    )


def test_tenant_suspension_blocks_members_and_is_reversible(api, databases) -> None:  # type: ignore[no-untyped-def]
    org_admin = api.signup("Suspended Org")
    pa = _make_platform_admin(api, databases)
    r = api.client.post(
        f"/api/v1/platform/tenants/{org_admin.tenant_id}/suspend", headers=pa.auth
    )
    assert r.status_code == 200 and r.json()["status"] == "suspended"
    blocked = api.client.get("/api/v1/auth/me", headers=org_admin.auth)
    assert blocked.status_code == 403 and blocked.json()["code"] == "TENANT_INACTIVE"
    assert api.login(org_admin.email).status_code == 403
    api.client.post(
        f"/api/v1/platform/tenants/{org_admin.tenant_id}/reactivate", headers=pa.auth
    )
    assert api.client.get("/api/v1/auth/me", headers=org_admin.auth).status_code == 200
    with databases.owner.connect() as c:
        n = c.execute(
            text(
                "SELECT count(*) FROM platform_audit_event WHERE action LIKE 'platform.tenant_%'"
            )
        ).scalar_one()
    assert n >= 2
