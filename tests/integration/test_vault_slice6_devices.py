"""Vault Slice 6 integration tests: mobile/desktop device registration, revocation & RLS."""

from __future__ import annotations

import pytest

from tests.integration.conftest import Api

pytestmark = pytest.mark.integration


def test_vault_slice6_device_registration_revocation_and_isolation(api: Api) -> None:
    admin_a = api.signup("Vault Slice6 Org A")
    admin_b = api.signup("Vault Slice6 Org B")
    emp_a = api.invite_and_accept(admin_a, ["employee"])

    # 1. Register device for admin_a
    reg_res = api.client.post(
        "/api/v1/auth/devices/register",
        headers=admin_a.auth,
        json={
            "device_name": "Admin Windows Workstation",
            "platform": "windows",
            "device_fingerprint": "win-fp-12345678",
            "app_version": "1.0.0",
            "biometric_enabled": True,
        },
    )
    assert reg_res.status_code == 201, reg_res.text
    dev_id = reg_res.json()["id"]

    # 2. Cross-tenant isolation & unauthorized revocation checks
    assert api.client.get("/api/v1/auth/devices", headers=admin_b.auth).json()["items"] == []
    assert (
        api.client.delete(
            f"/api/v1/auth/devices/{dev_id}", headers=admin_b.auth
        ).status_code
        == 404
    )
    assert (
        api.client.delete(
            f"/api/v1/auth/devices/{dev_id}", headers=emp_a.auth
        ).status_code
        == 403
    )

    # 3. Revoke device -> invalidates linked session immediately
    rev_res = api.client.delete(f"/api/v1/auth/devices/{dev_id}", headers=admin_a.auth)
    assert rev_res.status_code == 200
    assert rev_res.json()["revoked"] is True

    # Linked session can no longer call Vault APIs
    assert api.client.get("/api/v1/vault/items", headers=admin_a.auth).status_code == 401

    # Re-login as admin_a & verify device.registered / device.revoked SecurityEvents exist
    fresh_tok = api.login(admin_a.email).json()["access_token"]
    events = api.client.get(
        "/api/v1/security-audit/events?category=device",
        headers={"Authorization": f"Bearer {fresh_tok}"},
    ).json()["items"]
    actions = {e["action"] for e in events}
    assert "device.registered" in actions
    assert "device.revoked" in actions
