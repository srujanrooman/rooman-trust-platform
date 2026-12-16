"""Happy-path journey and authentication behaviour (register -> org -> invite -> roles)."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from tests.integration.conftest import PASSWORD

pytestmark = pytest.mark.integration


def test_expected_result_journey(api) -> None:  # type: ignore[no-untyped-def]
    """The Step 13 acceptance journey, end to end."""
    admin = api.signup("Journey Org")
    me = api.client.get("/api/v1/auth/me", headers=admin.auth).json()
    assert me["roles"] == ["tenant_admin"]
    assert "vault.item.reveal" not in me["permissions"]

    member = api.invite_and_accept(admin, ["employee"])
    members = api.client.get("/api/v1/members", headers=admin.auth).json()["items"]
    assert {m["email"] for m in members} == {admin.email, member.email}

    # Promote the invited employee to procurement manager, then verify their access changed.
    target = next(m for m in members if m["email"] == member.email)
    assert api.client.get("/api/v1/members", headers=member.auth).status_code == 403
    r = api.client.put(
        f"/api/v1/members/{target['membership_id']}/roles",
        headers=admin.auth,
        json={"role_keys": ["procurement_manager"]},
    )
    assert r.status_code == 200 and r.json()["roles"] == ["procurement_manager"]
    assert api.client.get("/api/v1/members", headers=member.auth).status_code == 200


def test_register_is_enumeration_safe(api) -> None:  # type: ignore[no-untyped-def]
    email, _ = api.register()
    again = api.client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": PASSWORD,
            "display_name": "X",
            "organization_name": "Other Org",
        },
    )
    assert again.status_code == 202 and again.json() == {"status": "accepted"}


def test_weak_password_rejected(api) -> None:  # type: ignore[no-untyped-def]
    r = api.client.post(
        "/api/v1/auth/register",
        json={
            "email": "weak@example.com",
            "password": "short",
            "display_name": "X",
            "organization_name": "Weak Org",
        },
    )
    assert r.status_code == 422


def test_login_failures_are_uniform(api) -> None:  # type: ignore[no-untyped-def]
    email, _ = api.register()
    wrong = api.login(email, "wrong-password-123")
    unknown = api.login(f"nobody-{uuid.uuid4().hex[:6]}@example.com", "whatever-password-1")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["detail"] == unknown.json()["detail"]
    assert wrong.json()["code"] == unknown.json()["code"] == "INVALID_CREDENTIALS"


def test_lockout_after_repeated_failures(api) -> None:  # type: ignore[no-untyped-def]
    email, pw = api.register()
    for _ in range(5):
        assert api.login(email, "wrong-password-123").status_code == 401
    # Correct password is refused while locked, with the same uniform error.
    r = api.login(email, pw)
    assert r.status_code == 401 and r.json()["code"] == "INVALID_CREDENTIALS"


def test_refresh_rotation_and_reuse_detection(api) -> None:  # type: ignore[no-untyped-def]
    email, pw = api.register()
    browser = api.new_client()
    assert api.login(email, pw, browser).status_code == 200
    old_cookie = browser.cookies.get("trust_refresh")
    assert old_cookie

    r1 = browser.post("/api/v1/auth/refresh")
    assert r1.status_code == 200
    new_cookie = browser.cookies.get("trust_refresh")
    assert new_cookie != old_cookie

    # Replaying the already-rotated credential is treated as theft: session is killed.
    thief = api.new_client()
    thief.cookies.set("trust_refresh", old_cookie, path="/api/v1/auth")
    assert thief.post("/api/v1/auth/refresh").status_code == 401
    # ...which also invalidates the legitimate holder's current credential.
    assert browser.post("/api/v1/auth/refresh").status_code == 401
    assert (
        api.client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {r1.json()['access_token']}"},
        ).status_code
        == 401
    )


def test_refresh_rejects_foreign_origin(api) -> None:  # type: ignore[no-untyped-def]
    email, pw = api.register()
    browser = api.new_client()
    api.login(email, pw, browser)
    r = browser.post("/api/v1/auth/refresh", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


def test_logout_revokes_session_immediately(api) -> None:  # type: ignore[no-untyped-def]
    email, pw = api.register()
    browser = api.new_client()
    token = api.login(email, pw, browser).json()["access_token"]
    h = {"Authorization": f"Bearer {token}"}
    assert browser.get("/api/v1/auth/me", headers=h).status_code == 200
    assert browser.post("/api/v1/auth/logout").status_code == 204
    assert browser.get("/api/v1/auth/me", headers=h).status_code == 401
    assert browser.post("/api/v1/auth/refresh").status_code == 401


def test_password_reset_flow_single_use_and_revokes_sessions(api) -> None:  # type: ignore[no-untyped-def]
    email, pw = api.register()
    old = api.login(email, pw).json()["access_token"]
    # Unknown email answers identically.
    assert (
        api.client.post(
            "/api/v1/auth/password-reset/request", json={"email": "ghost@example.com"}
        ).status_code
        == 202
    )
    assert (
        api.client.post("/api/v1/auth/password-reset/request", json={"email": email}).status_code
        == 202
    )
    token = api.last_link_token(email)
    new_pw = "another-long-passphrase-9"
    ok = api.client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": token, "new_password": new_pw},
    )
    assert ok.status_code == 204
    again = api.client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": token, "new_password": new_pw},
    )
    assert again.status_code == 422  # single use
    assert (
        api.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {old}"}).status_code
        == 401
    )
    assert api.login(email, pw).status_code == 401
    assert api.login(email, new_pw).status_code == 200


def test_expired_reset_token_rejected(api, databases) -> None:  # type: ignore[no-untyped-def]
    email, _ = api.register()
    api.client.post("/api/v1/auth/password-reset/request", json={"email": email})
    token = api.last_link_token(email)
    with databases.owner.begin() as c:
        c.execute(text("UPDATE password_reset_token SET expires_at = now() - interval '1 minute'"))
    r = api.client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": token, "new_password": "another-long-passphrase-9"},
    )
    assert r.status_code == 422


def test_audit_trail_records_security_events(api) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup("Audit Org")
    api.invite_and_accept(admin, ["employee"])
    events = api.client.get("/api/v1/audit-events", headers=admin.auth).json()["items"]
    actions = {e["action"] for e in events}
    assert {
        "tenant.created",
        "auth.login",
        "invitation.created",
        "invitation.accepted",
    } <= actions
    # No secret material ever lands in audit metadata.
    assert "token" not in str(events).lower().replace("auth.login", "")


def test_settings_endpoint_hides_infrastructure_config_and_enforces_roles(api) -> None:  # type: ignore[no-untyped-def]
    admin = api.signup("Settings Org")
    employee = api.invite_and_accept(admin, ["employee"])

    # Unauthenticated and ordinary members are rejected.
    assert api.client.get("/api/v1/settings").status_code == 401
    assert api.client.get("/api/v1/settings", headers=employee.auth).status_code == 403

    # A tenant admin sees only tenant-scoped data, never infrastructure configuration.
    r = api.client.get("/api/v1/settings", headers=admin.auth)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["tenant_id"] == admin.tenant_id
    for leaked in (
        "cors_origin_list",
        "allowed_host_list",
        "max_upload_bytes",
        "docs_enabled",
        "docs_allowed_origins",
    ):
        assert leaked not in body


def test_simultaneous_refresh_with_same_cookie_is_replay_and_revokes_session(api) -> None:  # type: ignore[no-untyped-def]
    """Two tabs rotating with the same cookie at once: strict policy, no grace window.

    The session row is locked, so exactly one rotation wins and the loser is a replay of an
    already-rotated credential. That is treated as theft and revokes the whole session, which is
    why the web client serialises refreshes across tabs (see apps/web/src/services/api.ts).
    """
    import threading

    email, pw = api.register()
    tab_a = api.new_client()
    assert api.login(email, pw, tab_a).status_code == 200
    cookie = tab_a.cookies.get("trust_refresh")
    assert cookie

    tab_b = api.new_client()
    tab_b.cookies.set("trust_refresh", cookie, path="/api/v1/auth")
    clients = [tab_a, tab_b]
    barrier = threading.Barrier(2)
    results: list[tuple[int, object]] = []

    def go(c) -> None:  # type: ignore[no-untyped-def]
        barrier.wait()
        results.append((c.post("/api/v1/auth/refresh").status_code, c))

    threads = [threading.Thread(target=go, args=(c,)) for c in clients]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    codes = sorted(code for code, _ in results)
    assert codes == [200, 401], codes
    # The loser's replay revoked the session, so even the winner's fresh credential is dead.
    winner = next(c for code, c in results if code == 200)
    assert winner.post("/api/v1/auth/refresh").status_code == 401  # type: ignore[attr-defined]
