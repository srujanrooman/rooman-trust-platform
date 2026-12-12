"""Official Rooman Trust Vault Python SDK using existing REST APIs."""

from __future__ import annotations

import contextlib
from typing import Any

import httpx


class RoomanVaultError(RuntimeError):
    def __init__(self, status_code: int, message: str, code: str | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code


class RoomanVaultClient:
    """Tenant-scoped REST client for Rooman Trust Vault. Never logs secret material."""

    def __init__(
        self,
        base_url: str,
        *,
        access_token: str | None = None,
        api_key: str | None = None,
        timeout: float = 15.0,
        verify_tls: bool = True,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._access_token = access_token
        self._api_key = api_key
        self._client = httpx.Client(
            timeout=timeout,
            verify=verify_tls,
            transport=transport,
            follow_redirects=False,
        )

    def close(self) -> None:
        self._client.close()

    def _headers(self) -> dict[str, str]:
        hdrs = {"Accept": "application/json"}
        if self._access_token:
            hdrs["Authorization"] = f"Bearer {self._access_token}"
        elif self._api_key:
            hdrs["X-API-Key"] = self._api_key
        return hdrs

    def _req(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> Any:
        resp = self._client.request(
            method,
            f"{self.base_url}{path}",
            headers=self._headers(),
            json=json_body,
            params=params,
        )
        if resp.status_code >= 400:
            detail = f"HTTP {resp.status_code}"
            code = None
            with contextlib.suppress(Exception):
                err = resp.json()
                detail = str(err.get("detail") or err.get("title") or detail)
                code = err.get("code")
            raise RoomanVaultError(resp.status_code, detail, code)
        if resp.status_code == 204 or not resp.content:
            return None
        ctype = resp.headers.get("content-type", "")
        if "application/json" in ctype:
            return resp.json()
        return resp.content

    def login(self, email: str, password: str, *, totp_code: str | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {"email": email, "password": password}
        if totp_code:
            body["totp_code"] = totp_code
        data = self._req("POST", "/api/v1/auth/login", json_body=body)
        self._access_token = data["access_token"]
        return data

    def logout(self) -> None:
        if self._access_token:
            try:
                self._req("POST", "/api/v1/auth/logout")
            finally:
                self._access_token = None

    def step_up(
        self, *, password: str | None = None, totp_code: str | None = None
    ) -> dict[str, Any]:
        body: dict[str, Any] = {}
        if password:
            body["password"] = password
        if totp_code:
            body["totp_code"] = totp_code
        return self._req("POST", "/api/v1/auth/step-up", json_body=body)

    def me(self) -> dict[str, Any]:
        return self._req("GET", "/api/v1/auth/me")

    def list_items(
        self, *, kind: str | None = None, status: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"limit": limit}
        if kind:
            params["kind"] = kind
        if status:
            params["status"] = status
        return self._req("GET", "/api/v1/vault/items", params=params)["items"]

    def create_item(
        self,
        *,
        kind: str,
        name: str,
        secret_value: str,
        description: str | None = None,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        return self._req(
            "POST",
            "/api/v1/vault/items",
            json_body={
                "kind": kind,
                "name": name,
                "secret_value": secret_value,
                "description": description,
                "tags": tags or [],
            },
        )

    def update_item_metadata(
        self,
        item_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {}
        if name is not None:
            body["name"] = name
        if description is not None:
            body["description"] = description
        if tags is not None:
            body["tags"] = tags
        return self._req("PATCH", f"/api/v1/vault/items/{item_id}", json_body=body)

    def rotate_item(self, item_id: str, secret_value: str) -> dict[str, Any]:
        return self._req(
            "POST",
            f"/api/v1/vault/items/{item_id}/rotate",
            json_body={"secret_value": secret_value},
        )

    def archive_item(self, item_id: str, reason: str = "Archived via SDK") -> dict[str, Any]:
        return self._req(
            "POST", f"/api/v1/vault/items/{item_id}/archive", json_body={"reason": reason}
        )

    def reveal_item(self, item_id: str, justification: str) -> dict[str, Any]:
        return self._req(
            "POST",
            f"/api/v1/vault/items/{item_id}/reveal",
            json_body={"justification": justification},
        )

    def generate_password(self, *, length: int = 20) -> dict[str, Any]:
        return self._req(
            "POST", "/api/v1/vault/generate-password", json_body={"length": length}
        )

    def get_health(self) -> dict[str, Any]:
        return self._req("GET", "/api/v1/vault/health")

    def list_security_events(self, *, limit: int = 50) -> list[dict[str, Any]]:
        return self._req("GET", "/api/v1/security-audit/events", params={"limit": limit})["items"]

    def verify_audit_chain(self) -> dict[str, Any]:
        return self._req("GET", "/api/v1/security-audit/events/verify-chain")

    def export_audit_report(self, fmt: str = "csv") -> bytes:
        created = self._req("POST", "/api/v1/security-audit/exports", json_body={"format": fmt})
        return self._req("GET", f"/api/v1/security-audit/exports/{created['id']}/download")

    def list_devices(self) -> list[dict[str, Any]]:
        return self._req("GET", "/api/v1/auth/devices")["items"]

    def list_sessions(self) -> list[dict[str, Any]]:
        return self._req("GET", "/api/v1/auth/sessions")["items"]

    def create_api_key(self, name: str, scopes: list[str]) -> dict[str, Any]:
        return self._req(
            "POST",
            "/api/v1/integrations/api-keys",
            json_body={"name": name, "scopes": scopes},
        )

    def list_api_keys(self) -> list[dict[str, Any]]:
        return self._req("GET", "/api/v1/integrations/api-keys")["items"]

    def revoke_api_key(self, key_id: str) -> dict[str, Any]:
        return self._req("DELETE", f"/api/v1/integrations/api-keys/{key_id}")

    def workload_sync_secret(
        self, item_id: str, *, namespace: str, workload_name: str
    ) -> dict[str, Any]:
        return self._req(
            "POST",
            "/api/v1/integrations/vault/sync-secret",
            json_body={
                "item_id": item_id,
                "namespace": namespace,
                "workload_name": workload_name,
            },
        )
