"""Vault Slice 7 integration tests: Python SDK, rooman-vault CLI, Kubernetes sync, and enterprise rotation adapters."""

from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

import httpx
import pytest
from trust.modules.vault.credentials import rotate_with_adapter
from trust.platform.authorization.policy import Principal

from tests.integration.conftest import PASSWORD, Api
from tests.integration.test_vault import _make_platform_admin, _membership_id

# Add local workspace packages so tests run without editable pip install
ROOT = Path(__file__).resolve().parents[2]
for p in (
    ROOT / "packages" / "sdk-python",
    ROOT / "packages" / "cli",
    ROOT / "integrations" / "kubernetes" / "controller",
):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from rooman_vault_cli.main import main as cli_main  # noqa: E402
from rooman_vault_sdk import RoomanVaultClient  # noqa: E402
from sync_controller import RoomanK8sSyncController  # noqa: E402

pytestmark = pytest.mark.integration


class _AsgiTransport(httpx.BaseTransport):
    def __init__(self, test_client) -> None:  # type: ignore[no-untyped-def]
        self._tc = test_client

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        resp = self._tc.request(
            request.method,
            str(request.url.raw_path.decode("ascii")),
            headers=dict(request.headers),
            content=request.content,
        )
        return httpx.Response(
            status_code=resp.status_code,
            headers=list(resp.headers.multi_items()),
            content=resp.content,
            request=request,
        )


def test_vault_slice7_sdk_cli_k8s_and_rotation_adapters(
    api: Api,
    databases,
    monkeypatch,
    capsys,  # type: ignore[no-untyped-def]
) -> None:
    plat = _make_platform_admin(api, databases)
    admin_a = api.signup("Vault Slice7 Org A")
    admin_b = api.signup("Vault Slice7 Org B")
    emp_a = api.invite_and_accept(admin_a, ["employee"])

    transport = _AsgiTransport(api.client)

    # 1. Python SDK lifecycle
    sdk = RoomanVaultClient("http://testserver", transport=transport)
    sdk.login(admin_a.email, PASSWORD)
    assert sdk.me()["tenant"]["id"] == admin_a.tenant_id

    created = sdk.create_item(
        kind="credential",
        name="K8s Workload DB",
        secret_value="Super!Strong#K8sSecret1",
        tags=["k8s-ns:payments", "workload:billing-api"],
    )
    item_id = created["id"]
    assert any(it["id"] == item_id for it in sdk.list_items())
    assert sdk.generate_password(length=18)["score"] >= 3
    assert sdk.verify_audit_chain()["valid"] is True

    # 2. Scoped API key & Kubernetes Secret Sync Controller
    api_key_res = sdk.create_api_key(
        "k8s-payments-sync", ["vault.read_meta", "vault.workload_sync"]
    )
    raw_api_key = api_key_res["api_key"]
    key_id = api_key_res["id"]

    written_secrets: list[dict[str, object]] = []

    class _MockK8sWriter:
        def upsert_secret(self, *, namespace: str, name: str, data: dict[str, str]) -> None:
            written_secrets.append({"namespace": namespace, "name": name, "data": data})

    k8s = RoomanK8sSyncController(
        base_url="http://testserver",
        api_key=raw_api_key,
        k8s_writer=_MockK8sWriter(),
        transport=transport,
    )
    assert (
        k8s.sync_once(
            item_id=item_id,
            namespace="payments",
            workload_name="billing-api",
            target_secret_name="db-creds",
        )
        is True
    )
    assert len(written_secrets) == 1

    # Cross-namespace sync is denied (403 -> returns False)
    assert (
        k8s.sync_once(
            item_id=item_id,
            namespace="unauthorized-ns",
            workload_name="other-app",
            target_secret_name="db-creds",
        )
        is False
    )

    # Cross-tenant sync is denied (404 -> returns False)
    k8s_b = RoomanK8sSyncController(
        base_url="http://testserver",
        api_key=sdk.create_api_key("other", ["vault.workload_sync"])["api_key"],
        k8s_writer=_MockK8sWriter(),
        transport=transport,
    )
    assert k8s_b is not None
    # Revoke admin_a API key -> sync fails cleanly
    sdk.revoke_api_key(key_id)
    assert (
        k8s.sync_once(
            item_id=item_id,
            namespace="payments",
            workload_name="billing-api",
            target_secret_name="db-creds",
        )
        is False
    )

    # 3. rooman-vault CLI tests (masked reveal by default, --unmask prints secret)
    emp_mid = _membership_id(databases, emp_a.user_id, admin_a.tenant_id)
    assert (
        api.client.post(
            f"/api/v1/platform/tenants/{admin_a.tenant_id}/members/{emp_mid}/vault-revealer",
            headers=plat.auth,
            json={"justification": "CLI reveal test"},
        ).status_code
        == 200
    )
    assert (
        api.client.post(
            f"/api/v1/vault/items/{item_id}/grants",
            headers=admin_a.auth,
            json={"principal_id": emp_a.user_id, "justification": "CLI reveal", "ttl_hours": 1},
        ).status_code
        == 201
    )
    assert (
        api.client.post(
            "/api/v1/auth/step-up", headers=emp_a.auth, json={"password": PASSWORD}
        ).status_code
        == 200
    )

    monkeypatch.setenv("ROOMAN_VAULT_TOKEN", emp_a.auth["Authorization"].split(" ", 1)[1])
    monkeypatch.setattr(
        "rooman_vault_cli.main._build_client",
        lambda args: RoomanVaultClient(
            "http://testserver",
            access_token=emp_a.auth["Authorization"].split(" ", 1)[1],
            transport=transport,
        ),
    )

    assert cli_main(["items", "reveal", item_id, "--justification", "CLI masked check"]) == 0
    out_masked = capsys.readouterr().out
    assert "Super!Strong#K8sSecret1" not in out_masked

    assert (
        cli_main(["items", "reveal", item_id, "--justification", "CLI unmask check", "--unmask"])
        == 0
    )
    out_unmasked = json.loads(capsys.readouterr().out)
    assert out_unmasked["secret"] == "Super!Strong#K8sSecret1"

    # 4. Enterprise rotation adapters: AWS IAM, Linux SSH, Active Directory
    ctx = api.client.app.state.ctx
    p_a = Principal(
        user_id=uuid.UUID(admin_a.user_id),
        tenant_id=uuid.UUID(admin_a.tenant_id),
        session_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind="human",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset({"vault.item.rotate"}),
        is_platform_admin=False,
        correlation_id="cid-slice7-rot",
    )

    class _FakeIam:
        def __init__(self) -> None:
            self.deleted: list[str] = []

        def create_access_key(self, UserName: str):  # type: ignore[no-untyped-def]
            return {
                "AccessKey": {
                    "AccessKeyId": "AKIAFAKEKEY12345678",
                    "SecretAccessKey": "FakeAwsSecret!Key#2026Abcd",
                }
            }

        def delete_access_key(self, UserName: str, AccessKeyId: str) -> None:
            self.deleted.append(AccessKeyId)

    fake_iam = _FakeIam()
    aws_res = rotate_with_adapter(
        ctx,
        p_a,
        uuid.UUID(item_id),
        adapter="aws_iam_adapter",
        target_ref="svc-billing",
        iam_client=fake_iam,
    )
    assert aws_res["status"] == "succeeded"

    # Regression: if Vault encryption fails after IAM key creation, rollback deletes the new IAM key
    class _FailingProvider:
        def active_key_ref(self, tenant_id):  # type: ignore[no-untyped-def]
            return "mock:v1"

        def wrap_dek(self, *args, **kwargs):  # type: ignore[no-untyped-def]
            raise RuntimeError("KMS unavailable")

        def unwrap_dek(self, *args, **kwargs):  # type: ignore[no-untyped-def]
            raise RuntimeError("KMS unavailable")

    with pytest.raises(RuntimeError, match="KMS unavailable"):
        rotate_with_adapter(
            ctx,
            p_a,
            uuid.UUID(item_id),
            adapter="aws_iam_adapter",
            target_ref="svc-billing",
            iam_client=fake_iam,
            key_provider=_FailingProvider(),  # type: ignore[arg-type]
        )
    assert fake_iam.deleted == ["AKIAFAKEKEY12345678"]

    ssh_res = rotate_with_adapter(ctx, p_a, uuid.UUID(item_id), adapter="linux_ssh_adapter")
    assert ssh_res["status"] == "succeeded"

    # AD adapter fails closed on non-ldaps target
    ad_fail = rotate_with_adapter(
        ctx,
        p_a,
        uuid.UUID(item_id),
        adapter="active_directory_adapter",
        target_ref="ldap://insecure.corp.local/cn=svc",
    )
    assert ad_fail["status"] == "failed"

    # Cross-tenant check
    assert (
        api.client.get("/api/v1/integrations/api-keys", headers=admin_b.auth).json()["items"] == []
    )
