"""Vault Slice 3 integration tests: SCIM 2.0, directory sync, Vault groups, deprovisioning, escalation & RLS."""

from __future__ import annotations

import uuid

import pytest
from trust.platform.authorization.policy import Principal
from trust.platform.enterprise_identity.directory import (
    DirectoryGroupRecord,
    DirectoryUserRecord,
    MockDirectoryConnector,
    sync_directory_connection,
)

from tests.integration.conftest import Api

pytestmark = pytest.mark.integration


def test_vault_slice3_scim_directory_groups_and_isolation(api: Api) -> None:
    admin_a = api.signup("Vault Slice3 Org A")
    admin_b = api.signup("Vault Slice3 Org B")
    emp_a = api.invite_and_accept(admin_a, ["employee"])

    # 1. SCIM 2.0 discovery endpoints
    assert api.client.get("/api/v1/scim/v2/ServiceProviderConfig").status_code == 200
    assert api.client.get("/api/v1/scim/v2/Schemas").status_code == 200
    assert api.client.get("/api/v1/scim/v2/ResourceTypes").status_code == 200

    # 2. SCIM token creation, rotation, revocation
    tok_res = api.client.post(
        "/api/v1/enterprise-identity/scim-tokens",
        headers=admin_a.auth,
        json={"name": "Okta SCIM", "scopes": ["scim.read", "scim.write"]},
    )
    assert tok_res.status_code == 201, tok_res.text
    raw_tok_1 = tok_res.json()["token"]
    tok_1_id = tok_res.json()["id"]
    assert raw_tok_1.startswith("scim_")

    # List tokens never exposes raw token
    list_toks = api.client.get("/api/v1/enterprise-identity/scim-tokens", headers=admin_a.auth)
    assert list_toks.status_code == 200
    assert "token" not in list_toks.json()["items"][0]

    # Rotate token revokes old token immediately
    rot_res = api.client.post(
        f"/api/v1/enterprise-identity/scim-tokens/{tok_1_id}/rotate",
        headers=admin_a.auth,
    )
    assert rot_res.status_code == 200
    raw_tok_2 = rot_res.json()["token"]
    tok_2_id = rot_res.json()["id"]
    assert (
        api.client.get(
            "/api/v1/scim/v2/Users",
            headers={"Authorization": f"Bearer {raw_tok_1}"},
        ).status_code
        == 401
    )

    scim_hdr = {"Authorization": f"Bearer {raw_tok_2}"}

    # 3. SCIM Users CRUD, filter, suspend/reactivate, delete
    u_create = api.client.post(
        "/api/v1/scim/v2/Users",
        headers=scim_hdr,
        json={
            "externalId": "ext-u-1",
            "userName": "alice.scim@org-a.test",
            "displayName": "Alice SCIM",
            "active": True,
        },
    )
    assert u_create.status_code == 201, u_create.text
    scim_uid = u_create.json()["id"]

    u_filter = api.client.get(
        '/api/v1/scim/v2/Users?filter=userName eq "alice.scim@org-a.test"',
        headers=scim_hdr,
    )
    assert u_filter.status_code == 200
    assert u_filter.json()["totalResults"] == 1

    # Suspend via PATCH
    u_patch = api.client.patch(
        f"/api/v1/scim/v2/Users/{scim_uid}",
        headers=scim_hdr,
        json={"Operations": [{"op": "replace", "path": "active", "value": False}]},
    )
    assert u_patch.status_code == 200
    assert u_patch.json()["active"] is False

    # Reactivate via PUT
    u_put = api.client.put(
        f"/api/v1/scim/v2/Users/{scim_uid}",
        headers=scim_hdr,
        json={"displayName": "Alice Updated", "active": True},
    )
    assert u_put.status_code == 200
    assert u_put.json()["active"] is True
    assert u_put.json()["displayName"] == "Alice Updated"

    # 4. SCIM Groups & Bulk operations
    g_create = api.client.post(
        "/api/v1/scim/v2/Groups",
        headers=scim_hdr,
        json={
            "externalId": "ext-g-1",
            "displayName": "SCIM Security Team",
            "members": [{"value": scim_uid}],
        },
    )
    assert g_create.status_code == 201, g_create.text
    scim_gid = g_create.json()["id"]
    assert len(g_create.json()["members"]) == 1

    bulk_res = api.client.post(
        "/api/v1/scim/v2/Bulk",
        headers=scim_hdr,
        json={
            "Operations": [
                {
                    "method": "POST",
                    "path": "/Users",
                    "bulkId": "b1",
                    "data": {
                        "externalId": "ext-u-bulk",
                        "userName": "bob.bulk@org-a.test",
                        "displayName": "Bob Bulk",
                    },
                },
                {
                    "method": "PATCH",
                    "path": f"/Groups/{scim_gid}",
                    "bulkId": "b2",
                    "data": {
                        "Operations": [
                            {"op": "replace", "path": "displayName", "value": "SCIM SecOps"}
                        ]
                    },
                },
            ]
        },
    )
    assert bulk_res.status_code == 200, bulk_res.text
    assert bulk_res.json()["Operations"][0]["status"] == "201"
    assert bulk_res.json()["Operations"][1]["status"] == "200"

    # Deprovision user via SCIM DELETE -> preserves audit history
    assert (
        api.client.delete(f"/api/v1/scim/v2/Users/{scim_uid}", headers=scim_hdr).status_code == 204
    )
    assert (
        api.client.get(f"/api/v1/scim/v2/Users/{scim_uid}", headers=scim_hdr).json()["active"]
        is False
    )

    # Revoke active SCIM token -> blocked
    assert (
        api.client.delete(
            f"/api/v1/enterprise-identity/scim-tokens/{tok_2_id}",
            headers=admin_a.auth,
        ).status_code
        == 200
    )
    assert api.client.get("/api/v1/scim/v2/Users", headers=scim_hdr).status_code == 401

    # 5. Directory connections: reject non-TLS LDAP, handle unreachable LDAPS, and run mock sync
    bad_dir = api.client.post(
        "/api/v1/enterprise-identity/directories",
        headers=admin_a.auth,
        json={
            "name": "Insecure LDAP",
            "provider_type": "ldap",
            "host": "ldap.corp.local",
            "port": 389,
            "use_tls": False,
            "bind_dn": "cn=admin,dc=corp,dc=local",
            "bind_password": "secret-bind-password",
            "base_dn": "dc=corp,dc=local",
        },
    )
    assert bad_dir.status_code == 422

    # Unreachable LDAPS fails gracefully with DirectorySyncRun(status='failed')
    ldaps_dir = api.client.post(
        "/api/v1/enterprise-identity/directories",
        headers=admin_a.auth,
        json={
            "name": "Corp LDAPS",
            "provider_type": "ldap",
            "host": "127.0.0.1",
            "port": 63699,
            "use_tls": True,
            "verify_tls_cert": True,
            "bind_dn": "cn=admin,dc=corp,dc=local",
            "bind_password": "super-secret-ldap-pw",
            "base_dn": "dc=corp,dc=local",
        },
    )
    assert ldaps_dir.status_code == 201, ldaps_dir.text
    assert "super-secret-ldap-pw" not in ldaps_dir.text
    ldaps_id = ldaps_dir.json()["id"]

    fail_sync = api.client.post(
        f"/api/v1/enterprise-identity/directories/{ldaps_id}/sync",
        headers=admin_a.auth,
    )
    assert fail_sync.status_code == 200
    assert fail_sync.json()["status"] == "failed"

    # Mock directory connection + sync with group-role mapping & conflict resolution
    mock_dir = api.client.post(
        "/api/v1/enterprise-identity/directories",
        headers=admin_a.auth,
        json={
            "name": "Mock AD",
            "provider_type": "mock_directory",
            "host": "mock.local",
            "port": 636,
            "use_tls": True,
            "bind_dn": "cn=mock,dc=local",
            "bind_password": "mock-bind-password",
            "base_dn": "dc=local",
            "group_role_mapping": {"Directory Auditors": ["auditor"]},
            "conflict_resolution": "directory_wins",
        },
    )
    assert mock_dir.status_code == 201, mock_dir.text
    mock_dir_id = uuid.UUID(mock_dir.json()["id"])

    ctx = api.client.app.state.ctx
    principal_a = Principal(
        user_id=uuid.UUID(admin_a.user_id),
        tenant_id=uuid.UUID(admin_a.tenant_id),
        session_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind="human",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset({"user.manage", "user.read"}),
        is_platform_admin=False,
        correlation_id="test-dir-sync",
    )
    sync_out = sync_directory_connection(
        ctx,
        principal_a,
        mock_dir_id,
        connector=MockDirectoryConnector(
            users=[
                DirectoryUserRecord(
                    external_id="ad-1",
                    email="carol.ad@org-a.test",
                    display_name="Carol AD",
                )
            ],
            groups=[
                DirectoryGroupRecord(
                    external_id="ad-g1",
                    name="Directory Auditors",
                    member_external_ids=("ad-1",),
                )
            ],
        ),
    )
    assert sync_out["status"] == "succeeded"
    assert sync_out["users_created"] == 1
    assert sync_out["groups_synced"] == 1

    # 6. Vault Groups: privilege escalation prevention & group permission propagation
    esc_group = api.client.post(
        "/api/v1/enterprise-identity/groups",
        headers=admin_a.auth,
        json={"name": "Illegal Revealers", "role_keys": ["vault_revealer"]},
    )
    assert esc_group.status_code == 403

    # Employee cannot create groups
    assert (
        api.client.post(
            "/api/v1/enterprise-identity/groups",
            headers=emp_a.auth,
            json={"name": "Emp Group", "role_keys": ["employee"]},
        ).status_code
        == 403
    )

    # Valid group with auditor role grants audit.read to emp_a
    ok_group = api.client.post(
        "/api/v1/enterprise-identity/groups",
        headers=admin_a.auth,
        json={"name": "Vault Auditors", "role_keys": ["auditor"]},
    )
    assert ok_group.status_code == 201, ok_group.text
    vg_id = ok_group.json()["id"]

    # Fetch emp_a membership_id via members endpoint
    members_res = api.client.get("/api/v1/members", headers=admin_a.auth)
    assert members_res.status_code == 200
    emp_mid = next(
        m["membership_id"] for m in members_res.json()["items"] if m["user_id"] == emp_a.user_id
    )

    add_mem = api.client.post(
        f"/api/v1/enterprise-identity/groups/{vg_id}/members",
        headers=admin_a.auth,
        json={"membership_id": emp_mid},
    )
    assert add_mem.status_code == 200
    assert len(add_mem.json()["members"]) == 1

    # emp_a now has auditor's audit.read permission immediately on next request!
    assert api.client.get("/api/v1/audit-events", headers=emp_a.auth).status_code == 200

    # 7. Cross-tenant isolation (Org B sees 0 tokens/directories/groups)
    assert (
        api.client.get("/api/v1/enterprise-identity/scim-tokens", headers=admin_b.auth).json()[
            "items"
        ]
        == []
    )
    assert (
        api.client.get("/api/v1/enterprise-identity/directories", headers=admin_b.auth).json()[
            "items"
        ]
        == []
    )
    assert (
        api.client.get("/api/v1/enterprise-identity/groups", headers=admin_b.auth).json()["items"]
        == []
    )
    assert (
        api.client.post(
            f"/api/v1/enterprise-identity/directories/{ldaps_id}/sync",
            headers=admin_b.auth,
        ).status_code
        == 404
    )
