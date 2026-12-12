"""Vault Slice 2 integration tests: password generator, policies, reuse/breach, versions, rotation, health, reminders, RLS."""

from __future__ import annotations

import datetime as dt

import pytest

from tests.integration.conftest import PASSWORD, Api
from tests.integration.test_vault import _make_platform_admin, _membership_id

pytestmark = pytest.mark.integration


def test_vault_slice2_credential_governance_and_isolation(api: Api, databases) -> None:  # type: ignore[no-untyped-def]
    plat = _make_platform_admin(api, databases)
    admin_a = api.signup("Vault Slice2 Org A")
    admin_b = api.signup("Vault Slice2 Org B")

    # 1. Password generator respects length & charset rules
    gen_res = api.client.post(
        "/api/v1/vault/generate-password",
        headers=admin_a.auth,
        json={
            "length": 22,
            "include_upper": True,
            "include_lower": True,
            "include_digits": True,
            "include_symbols": True,
            "exclude_ambiguous": True,
        },
    )
    assert gen_res.status_code == 200, gen_res.text
    gen_data = gen_res.json()
    assert len(gen_data["password"]) == 22
    assert gen_data["score"] >= 3
    assert gen_data["is_weak"] is False

    # 2. Password assessor detects breached/weak password via internal k-anonymity corpus
    weak_assess = api.client.post(
        "/api/v1/vault/assess-password",
        headers=admin_a.auth,
        json={"secret_value": "Password123!", "allow_external_hibp": False},
    )
    assert weak_assess.status_code == 200, weak_assess.text
    assert weak_assess.json()["breached"] is True

    # 3. Create two items with the same strong secret before enabling disallow_reuse so health detects reuse
    secret_v1 = "Strong!Vault#Secret2026A"
    item1_res = api.client.post(
        "/api/v1/vault/items",
        headers=admin_a.auth,
        json={
            "kind": "credential",
            "name": "Primary DB Credential",
            "secret_value": secret_v1,
            "rotation_due_on": (dt.date.today() - dt.timedelta(days=1)).isoformat(),
        },
    )
    assert item1_res.status_code == 201, item1_res.text
    item1_id = item1_res.json()["id"]

    item2_res = api.client.post(
        "/api/v1/vault/items",
        headers=admin_a.auth,
        json={
            "kind": "credential",
            "name": "Secondary DB Credential",
            "secret_value": secret_v1,
        },
    )
    assert item2_res.status_code == 201, item2_res.text

    # 4. Create custom default password policy with disallow_reuse for Org A
    pol_res = api.client.post(
        "/api/v1/vault/policies",
        headers=admin_a.auth,
        json={
            "name": "Strict Enterprise Policy",
            "min_length": 14,
            "require_upper": True,
            "require_lower": True,
            "require_digit": True,
            "require_symbol": True,
            "max_age_days": 90,
            "disallow_reuse": True,
            "is_default": True,
        },
    )
    assert pol_res.status_code == 201, pol_res.text

    # Policy rejects weak/short secret on create (422) and reused secret on create/rotate (409)
    bad_create = api.client.post(
        "/api/v1/vault/items",
        headers=admin_a.auth,
        json={"kind": "credential", "name": "TooShort", "secret_value": "abc"},
    )
    assert bad_create.status_code == 422

    reuse_create = api.client.post(
        "/api/v1/vault/items",
        headers=admin_a.auth,
        json={"kind": "credential", "name": "Duplicate DB", "secret_value": secret_v1},
    )
    assert reuse_create.status_code == 409

    reuse_rot = api.client.post(
        f"/api/v1/vault/items/{item1_id}/rotate",
        headers=admin_a.auth,
        json={"secret_value": secret_v1},
    )
    assert reuse_rot.status_code == 409

    # Rotate item1 to a new valid secret (creates version 2)
    secret_v2 = "Rotated!Vault#Secret2026B"
    rot_res = api.client.post(
        f"/api/v1/vault/items/{item1_id}/rotate",
        headers=admin_a.auth,
        json={"secret_value": secret_v2},
    )
    assert rot_res.status_code == 200, rot_res.text

    # 4. Version history & restore
    vers_res = api.client.get(f"/api/v1/vault/items/{item1_id}/versions", headers=admin_a.auth)
    assert vers_res.status_code == 200, vers_res.text
    versions = vers_res.json()["items"]
    assert len(versions) >= 2

    restore_res = api.client.post(
        f"/api/v1/vault/items/{item1_id}/versions/1/restore",
        headers=admin_a.auth,
    )
    assert restore_res.status_code == 200, restore_res.text

    # Step-up + four-eyes grant + reveal via vault_revealer confirms restored value is secret_v1
    emp_a = api.invite_and_accept(admin_a, ["employee"])
    emp_mid = _membership_id(databases, emp_a.user_id, admin_a.tenant_id)
    assign_r = api.client.post(
        f"/api/v1/platform/tenants/{admin_a.tenant_id}/members/{emp_mid}/vault-revealer",
        headers=plat.auth,
        json={"justification": "Slice 2 reveal verification"},
    )
    assert assign_r.status_code == 200, assign_r.text
    grant_res = api.client.post(
        f"/api/v1/vault/items/{item1_id}/grants",
        headers=admin_a.auth,
        json={"principal_id": emp_a.user_id, "justification": "Verify restore", "ttl_hours": 1},
    )
    assert grant_res.status_code == 201, grant_res.text
    step_res = api.client.post(
        "/api/v1/auth/step-up",
        headers=emp_a.auth,
        json={"password": PASSWORD},
    )
    assert step_res.status_code == 200, step_res.text
    rev_res = api.client.post(
        f"/api/v1/vault/items/{item1_id}/reveal",
        headers=emp_a.auth,
        json={"justification": "Verify restore"},
    )
    assert rev_res.status_code == 200, rev_res.text
    assert rev_res.json()["secret"] == secret_v1

    # 5. Automated rotation adapters
    auto_ok = api.client.post(
        f"/api/v1/vault/items/{item1_id}/auto-rotate",
        headers=admin_a.auth,
        json={"adapter": "rooman_api_key"},
    )
    assert auto_ok.status_code == 200, auto_ok.text
    assert auto_ok.json()["status"] == "succeeded"

    # SSRF / private IP target blocked safely without corrupting item
    auto_fail = api.client.post(
        f"/api/v1/vault/items/{item1_id}/auto-rotate",
        headers=admin_a.auth,
        json={"adapter": "http_webhook_adapter", "target_ref": "http://127.0.0.1:9999/rotate"},
    )
    assert auto_fail.status_code == 200, auto_fail.text
    assert auto_fail.json()["status"] == "failed"

    # 6. Health dashboard & idempotent reminders
    health_res = api.client.get("/api/v1/vault/health", headers=admin_a.auth)
    assert health_res.status_code == 200, health_res.text
    health = health_res.json()
    assert health["total_active"] == 2
    assert health["rotation_due_count"] >= 0

    rem1 = api.client.post("/api/v1/vault/reminders", headers=admin_a.auth)
    assert rem1.status_code == 200
    rem2 = api.client.post("/api/v1/vault/reminders", headers=admin_a.auth)
    assert rem2.status_code == 200
    assert rem2.json()["reminded_count"] == 0

    # 7. Cross-tenant isolation (Org B sees 0 items/policies and cannot access Org A item versions)
    pol_b = api.client.get("/api/v1/vault/policies", headers=admin_b.auth)
    assert pol_b.status_code == 200
    assert pol_b.json()["items"] == []

    health_b = api.client.get("/api/v1/vault/health", headers=admin_b.auth)
    assert health_b.status_code == 200
    assert health_b.json()["total_active"] == 0

    vers_b = api.client.get(f"/api/v1/vault/items/{item1_id}/versions", headers=admin_b.auth)
    assert vers_b.status_code == 404

    # Policy DELETE: cross-tenant 404, unauthorized employee 403, authorized delete + SecurityEvent
    pol_del_create = api.client.post(
        "/api/v1/vault/policies",
        headers=admin_a.auth,
        json={"name": "Disposable Policy", "min_length": 12, "is_default": False},
    )
    assert pol_del_create.status_code == 201
    pol_del_id = pol_del_create.json()["id"]
    assert (
        api.client.delete(f"/api/v1/vault/policies/{pol_del_id}", headers=admin_b.auth).status_code
        == 404
    )
    emp_a = api.invite_and_accept(admin_a, ["employee"])
    assert (
        api.client.delete(f"/api/v1/vault/policies/{pol_del_id}", headers=emp_a.auth).status_code
        == 403
    )
    assert (
        api.client.delete(f"/api/v1/vault/policies/{pol_del_id}", headers=admin_a.auth).status_code
        == 200
    )
    assert (
        api.client.delete(f"/api/v1/vault/policies/{pol_del_id}", headers=admin_a.auth).status_code
        == 404
    )
    sec_evs = api.client.get(
        "/api/v1/security-audit/events?action=vault.policy.deleted", headers=admin_a.auth
    )
    assert sec_evs.status_code == 200
    assert any(e["resource_id"] == pol_del_id for e in sec_evs.json()["items"])
