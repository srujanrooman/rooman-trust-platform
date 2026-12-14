"""Rooman Trust Kubernetes Secret Sync Controller.

Synchronizes authorized, namespace-tagged Vault items into Kubernetes Secrets using
a scoped `vault.workload_sync` API key. Never logs secret material.
"""

from __future__ import annotations

import base64
import logging
from typing import Any, Protocol

import httpx

log = logging.getLogger("rooman.k8s.sync")


class K8sSecretWriter(Protocol):
    def upsert_secret(
        self, *, namespace: str, name: str, data: dict[str, str]
    ) -> None: ...


class RoomanK8sSyncController:
    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        k8s_writer: K8sSecretWriter,
        verify_tls: bool = True,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._k8s = k8s_writer
        self._client = httpx.Client(
            timeout=10.0, verify=verify_tls, transport=transport, follow_redirects=False
        )

    def sync_once(
        self,
        *,
        item_id: str,
        namespace: str,
        workload_name: str,
        target_secret_name: str,
        secret_key: str = "value",
    ) -> bool:
        """Fetch scoped secret and upsert into target Kubernetes namespace."""
        try:
            resp = self._client.post(
                f"{self.base_url}/api/v1/integrations/vault/sync-secret",
                headers={"X-API-Key": self._api_key, "Content-Type": "application/json"},
                json={
                    "item_id": item_id,
                    "namespace": namespace,
                    "workload_name": workload_name,
                },
            )
            if resp.status_code != 200:
                log.warning(
                    "vault_k8s_sync_rejected status=%s namespace=%s item_id=%s",
                    resp.status_code,
                    namespace,
                    item_id,
                )
                return False
            body: dict[str, Any] = resp.json()
            encoded = base64.b64encode(str(body["secret"]).encode("utf-8")).decode("ascii")
            self._k8s.upsert_secret(
                namespace=namespace,
                name=target_secret_name,
                data={secret_key: encoded},
            )
            log.info("vault_k8s_sync_ok namespace=%s secret=%s", namespace, target_secret_name)
            return True
        except Exception as exc:  # noqa: BLE001
            # Preserve existing Kubernetes Secret on backend outage
            log.warning("vault_k8s_sync_error type=%s namespace=%s", type(exc).__name__, namespace)
            return False
