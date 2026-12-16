"""Integration & security tests for Vault Slice 1: TOTP, WebAuthn, step-up reveal, and sessions."""

from __future__ import annotations

import base64
import hashlib
import json
import struct
import time
import uuid

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.twofactor.totp import TOTP


def _b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def test_totp_enrollment_replay_protection_login_and_recovery_codes(api) -> None:
    admin = api.signup(f"MfaOrg {uuid.uuid4().hex[:6]}")

    # Enroll TOTP
    enr = api.client.post("/api/v1/auth/mfa/totp/enroll", headers=admin.auth)
    assert enr.status_code == 200, enr.text
    secret_b32 = enr.json()["secret"]
    assert "<svg" in enr.json()["qr_svg"]

    # Pad base32 secret to decode raw bytes
    padded = secret_b32 + "=" * (-len(secret_b32) % 8)
    raw_secret = base64.b32decode(padded)
    totp = TOTP(raw_secret, 6, hashes.SHA1(), 30)  # noqa: S303
    code_now = totp.generate(int(time.time())).decode("ascii")

    ver = api.client.post(
        "/api/v1/auth/mfa/totp/verify", headers=admin.auth, json={"code": code_now}
    )
    assert ver.status_code == 200, ver.text
    assert ver.json()["totp_enabled"] is True
    recovery_codes = ver.json()["recovery_codes"]
    assert len(recovery_codes) == 10

    # Login without TOTP must be rejected with 401 MFA_REQUIRED
    bad_login = api.client.post(
        "/api/v1/auth/login",
        json={"email": admin.email, "password": admin.password},
    )
    assert bad_login.status_code == 401
    assert bad_login.json()["code"] == "MFA_REQUIRED"

    # Replaying the exact same TOTP code must be rejected (replay protection)
    replay_login = api.client.post(
        "/api/v1/auth/login",
        json={"email": admin.email, "password": admin.password, "totp_code": code_now},
    )
    assert replay_login.status_code == 401

    # Single-use recovery code succeeds once and cannot be reused
    rc = recovery_codes[0]
    ok_login = api.client.post(
        "/api/v1/auth/login",
        json={"email": admin.email, "password": admin.password, "recovery_code": rc},
    )
    assert ok_login.status_code == 200, ok_login.text
    reuse_rc = api.client.post(
        "/api/v1/auth/login",
        json={"email": admin.email, "password": admin.password, "recovery_code": rc},
    )
    assert reuse_rc.status_code == 401


def test_webauthn_registration_assertion_and_cloning_protection(api) -> None:
    admin = api.signup(f"WebAuthnOrg {uuid.uuid4().hex[:6]}")
    priv = ec.generate_private_key(ec.SECP256R1())
    pub_pem = (
        priv.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode("utf-8")
    )
    cred_id = _b64u(uuid.uuid4().bytes)

    reg_opts = api.client.post("/api/v1/auth/webauthn/register/options", headers=admin.auth)
    assert reg_opts.status_code == 200, reg_opts.text
    challenge = reg_opts.json()["challenge"]
    rp_id = reg_opts.json()["rp"]["id"]

    reg_cd = _b64u(json.dumps({"type": "webauthn.create", "challenge": challenge}).encode("utf-8"))
    reg_ver = api.client.post(
        "/api/v1/auth/webauthn/register/verify",
        headers=admin.auth,
        json={
            "credential_id": cred_id,
            "client_data_json": reg_cd,
            "public_key_pem": pub_pem,
            "alg": "ES256",
            "label": "YubiKey 5",
        },
    )
    assert reg_ver.status_code == 201, reg_ver.text

    # Authenticate with valid assertion (sign_count = 1)
    auth_opts = api.client.post("/api/v1/auth/webauthn/authenticate/options", headers=admin.auth)
    assert auth_opts.status_code == 200
    a_chal = auth_opts.json()["challenge"]
    cd_bytes = json.dumps({"type": "webauthn.get", "challenge": a_chal}).encode("utf-8")
    auth_data = (
        hashlib.sha256(rp_id.encode("utf-8")).digest() + bytes([0x01]) + struct.pack(">I", 1)
    )
    sig = priv.sign(auth_data + hashlib.sha256(cd_bytes).digest(), ec.ECDSA(hashes.SHA256()))

    ok_auth = api.client.post(
        "/api/v1/auth/webauthn/authenticate/verify",
        headers=admin.auth,
        json={
            "credential_id": cred_id,
            "client_data_json": _b64u(cd_bytes),
            "authenticator_data": _b64u(auth_data),
            "signature": _b64u(sig),
        },
    )
    assert ok_auth.status_code == 200, ok_auth.text
    assert ok_auth.json()["step_up_valid"] is True

    # Sign count regression (sign_count = 1 <= stored 1) rejected as potential cloned key
    auth_opts2 = api.client.post("/api/v1/auth/webauthn/authenticate/options", headers=admin.auth)
    a_chal2 = auth_opts2.json()["challenge"]
    cd_bytes2 = json.dumps({"type": "webauthn.get", "challenge": a_chal2}).encode("utf-8")
    sig2 = priv.sign(auth_data + hashlib.sha256(cd_bytes2).digest(), ec.ECDSA(hashes.SHA256()))
    cloned = api.client.post(
        "/api/v1/auth/webauthn/authenticate/verify",
        headers=admin.auth,
        json={
            "credential_id": cred_id,
            "client_data_json": _b64u(cd_bytes2),
            "authenticator_data": _b64u(auth_data),
            "signature": _b64u(sig2),
        },
    )
    assert cloned.status_code == 401


def test_step_up_required_on_vault_reveal_and_session_revocation(api, databases) -> None:
    admin = api.signup(f"StepUpOrg {uuid.uuid4().hex[:6]}")
    other = api.signup(f"OtherOrg {uuid.uuid4().hex[:6]}")

    # Create a vault item and grant reveal to a second admin (or enable TOTP on a second session)
    item = api.client.post(
        "/api/v1/vault/items",
        headers=admin.auth,
        json={"kind": "api_key", "name": "Prod Key", "secret_value": "super-secret-xyz"},
    )
    assert item.status_code == 201, item.text
    item_id = item.json()["id"]

    # Assign vault_revealer via platform admin
    from sqlalchemy import text

    with databases.owner.begin() as c:
        c.execute(
            text(
                "UPDATE app_user SET is_platform_admin = true, email_verified = true WHERE id = :u"
            ),
            {"u": uuid.UUID(admin.user_id)},
        )
        mid = c.execute(
            text("SELECT id FROM membership WHERE user_id = :u AND tenant_id = :t"),
            {"u": uuid.UUID(admin.user_id), "t": uuid.UUID(admin.tenant_id)},
        ).scalar_one()

    # Enroll TOTP on admin -> step-up will now be required on a fresh session!
    enr = api.client.post("/api/v1/auth/mfa/totp/enroll", headers=admin.auth)
    raw_secret = base64.b32decode(enr.json()["secret"] + "=" * (-len(enr.json()["secret"]) % 8))
    totp = TOTP(raw_secret, 6, hashes.SHA1(), 30)  # noqa: S303
    ver = api.client.post(
        "/api/v1/auth/mfa/totp/verify",
        headers=admin.auth,
        json={"code": totp.generate(int(time.time())).decode("ascii")},
    )
    rc = ver.json()["recovery_codes"][0]

    # Fresh login using recovery code (step_up_verified_at is NULL on this fresh session)
    fresh = api.client.post(
        "/api/v1/auth/login",
        json={"email": admin.email, "password": admin.password, "recovery_code": rc},
    )
    assert fresh.status_code == 200
    fresh_headers = {"Authorization": f"Bearer {fresh.json()['access_token']}"}

    # Grant admin reveal via second user or platform recovery grant
    assigned = api.client.post(
        f"/api/v1/platform/tenants/{admin.tenant_id}/members/{mid}/vault-revealer",
        headers=fresh_headers,
        json={"justification": "Assign vault revealer for step-up test"},
    )
    assert assigned.status_code == 200, assigned.text
    rec = api.client.post(
        f"/api/v1/platform/tenants/{admin.tenant_id}/vault-recovery-grant",
        headers=fresh_headers,
        json={
            "item_id": item_id,
            "membership_id": str(mid),
            "justification": "Emergency recovery grant for step-up test",
            "ttl_hours": 1,
        },
    )
    assert rec.status_code == 201, rec.text

    # Reveal without step-up must fail with 403 STEP_UP_REQUIRED
    denied = api.client.post(
        f"/api/v1/vault/items/{item_id}/reveal",
        headers=fresh_headers,
        json={"justification": "Need to inspect key"},
    )
    assert denied.status_code == 403
    assert denied.json()["code"] == "STEP_UP_REQUIRED"

    # Perform step-up with password, then reveal succeeds
    su = api.client.post(
        "/api/v1/auth/step-up",
        headers=fresh_headers,
        json={"password": admin.password},
    )
    assert su.status_code == 200
    ok = api.client.post(
        f"/api/v1/vault/items/{item_id}/reveal",
        headers=fresh_headers,
        json={"justification": "Need to inspect key"},
    )
    assert ok.status_code == 200
    assert ok.json()["secret"] == "super-secret-xyz"

    # Session listing & cross-user revocation isolation
    sess_list = api.client.get("/api/v1/auth/sessions", headers=fresh_headers)
    assert sess_list.status_code == 200
    items = sess_list.json()["items"]
    assert len(items) >= 2
    cur_id = next(s["id"] for s in items if s["is_current"])
    assert (
        api.client.delete(f"/api/v1/auth/sessions/{cur_id}", headers=other.auth).status_code == 404
    )
    rev_others = api.client.post("/api/v1/auth/sessions/revoke-others", headers=fresh_headers)
    assert rev_others.status_code == 200
    assert rev_others.json()["revoked_count"] >= 1
