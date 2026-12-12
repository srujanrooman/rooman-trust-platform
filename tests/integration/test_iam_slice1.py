"""IAM Slice 1 integration tests: profile update, change-password, and custom tenant RBAC roles."""

from __future__ import annotations

from conftest import PASSWORD, Api


def test_iam_profile_change_password_and_custom_roles(api: Api) -> None:
    admin_a = api.signup("IAM Org A")
    admin_b = api.signup("IAM Org B")
    emp_a = api.invite_and_accept(admin_a, ["employee"])

    # 1. Profile display_name update
    upd = api.client.patch(
        "/api/v1/auth/me",
        headers=admin_a.auth,
        json={"display_name": "Updated Admin A"},
    )
    assert upd.status_code == 200, upd.text
    assert upd.json()["display_name"] == "Updated Admin A"

    # 2. Change password (wrong current -> 401; valid -> revokes other sessions)
    bad_pw = api.client.post(
        "/api/v1/auth/change-password",
        headers=emp_a.auth,
        json={"current_password": "WrongPassword!99", "new_password": "NewStrong!Password#2026"},
    )
    assert bad_pw.status_code == 401

    new_pw = "NewStrong!Password#2026"
    ok_pw = api.client.post(
        "/api/v1/auth/change-password",
        headers=emp_a.auth,
        json={
            "current_password": PASSWORD,
            "new_password": new_pw,
            "revoke_other_sessions": True,
        },
    )
    assert ok_pw.status_code == 200, ok_pw.text
    assert ok_pw.json()["changed"] is True

    relogin = api.client.post(
        "/api/v1/auth/login",
        json={"email": emp_a.email, "password": new_pw},
    )
    assert relogin.status_code == 200, relogin.text

    # 3. Permission catalogue & Custom Tenant Roles
    perms_res = api.client.get("/api/v1/permissions", headers=admin_a.auth)
    assert perms_res.status_code == 200
    assert any(p["key"] == "vendor.read" for p in perms_res.json()["items"])

    # Privilege escalation guard: Tenant Admin cannot grant vault.item.reveal in a custom role
    esc_res = api.client.post(
        "/api/v1/roles",
        headers=admin_a.auth,
        json={
            "key": "rogue_revealer",
            "name": "Rogue Revealer",
            "permissions": ["vault.item.reveal"],
        },
    )
    assert esc_res.status_code == 403

    # Create custom role
    cr_res = api.client.post(
        "/api/v1/roles",
        headers=admin_a.auth,
        json={
            "key": "vendor_reviewer",
            "name": "Vendor Reviewer",
            "permissions": ["vendor.read", "contract.read"],
        },
    )
    assert cr_res.status_code == 201, cr_res.text
    role_id = cr_res.json()["id"]

    # Cross-tenant isolation: Org B cannot modify or delete Org A's custom role
    assert (
        api.client.put(
            f"/api/v1/roles/{role_id}",
            headers=admin_b.auth,
            json={"name": "Hijacked"},
        ).status_code
        == 404
    )
    assert (
        api.client.delete(f"/api/v1/roles/{role_id}", headers=admin_b.auth).status_code == 404
    )

    # Update & delete custom role in Org A
    upd_role = api.client.put(
        f"/api/v1/roles/{role_id}",
        headers=admin_a.auth,
        json={"name": "Vendor & Contract Reviewer", "permissions": ["vendor.read"]},
    )
    assert upd_role.status_code == 200
    assert upd_role.json()["permissions"] == ["vendor.read"]

    del_role = api.client.delete(f"/api/v1/roles/{role_id}", headers=admin_a.auth)
    assert del_role.status_code == 200
