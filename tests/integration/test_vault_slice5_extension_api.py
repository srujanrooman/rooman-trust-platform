"""Vault Slice 5 backend integration tests: browser extension autofill audit & isolation."""

from __future__ import annotations

import pytest

from tests.integration.conftest import Api

pytestmark = pytest.mark.integration


def test_vault_slice5_extension_autofill_audit_and_isolation(api: Api) -> None:
    admin_a = api.signup("Vault Slice5 Org A")
    admin_b = api.signup("Vault Slice5 Org B")
    emp_a = api.invite_and_accept(admin_a, ["employee"])

    item_res = api.client.post(
        "/api/v1/vault/items",
        headers=admin_a.auth,
        json={
            "kind": "credential",
            "name": "Portal Account",
            "secret_value": "Strong!Extension#Secret1",
            "description": "alice@org-a.test",
            "tags": ["origin:https://portal.org-a.test"],
        },
    )
    assert item_res.status_code == 201, item_res.text
    item_id = item_res.json()["id"]

    # Employee without vault.item.read_meta is denied
    assert (
        api.client.post(
            f"/api/v1/vault/items/{item_id}/autofill-audit",
            headers=emp_a.auth,
            json={"origin": "https://portal.org-a.test", "action_type": "autofill"},
        ).status_code
        == 403
    )

    # Cross-tenant Org B cannot record autofill audit on Org A item
    assert (
        api.client.post(
            f"/api/v1/vault/items/{item_id}/autofill-audit",
            headers=admin_b.auth,
            json={"origin": "https://portal.org-a.test", "action_type": "autofill"},
        ).status_code
        == 404
    )

    # Authorized admin_a records autofill audit -> SecurityEvent persisted
    ok_res = api.client.post(
        f"/api/v1/vault/items/{item_id}/autofill-audit",
        headers=admin_a.auth,
        json={"origin": "https://portal.org-a.test", "action_type": "autofill"},
    )
    assert ok_res.status_code == 200, ok_res.text
    assert ok_res.json()["recorded"] is True

    events = api.client.get(
        "/api/v1/security-audit/events?category=vault", headers=admin_a.auth
    ).json()["items"]
    assert any(e["action"] == "vault.extension.autofill" for e in events)
