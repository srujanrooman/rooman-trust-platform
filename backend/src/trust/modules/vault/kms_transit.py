"""HashiCorp Vault Transit KMS adapter for Rooman Vault DEK wrapping.

Security invariants:
- TLS verification is always enabled (system CA bundle or explicit CA cert path).
- Authentication token is never logged or included in exception messages.
- Production mode rejects non-HTTPS Vault Transit addresses.
- Key identifiers and mount paths are strictly validated against safe character sets.
- Ciphertext metadata (`vault:v{N}:...`) is preserved verbatim for key rotation.
"""

from __future__ import annotations

import base64
import json
import re
from typing import Any

import httpx

from trust.modules.vault.crypto import (
    DEK_BYTES,
    VaultCryptoError,
    VaultKeyProviderUnavailable,
)

_SAFE_KEY_RE = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")
_SAFE_MOUNT_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_TRANSIT_CIPHERTEXT_RE = re.compile(r"^vault:v\d+:[A-Za-z0-9+/=]+$")


def _validate_key_id(key_id: str) -> str:
    clean = key_id.strip()
    if not _SAFE_KEY_RE.match(clean):
        raise VaultCryptoError("invalid KMS key identifier")
    return clean


def _validate_mount(mount: str) -> str:
    clean = mount.strip().strip("/")
    if not _SAFE_MOUNT_RE.match(clean):
        raise VaultKeyProviderUnavailable("invalid Vault Transit mount name")
    return clean


def _encode_context(context: dict[str, str]) -> str:
    canonical = json.dumps(context, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return base64.b64encode(canonical).decode("ascii")


def parse_transit_key_version(wrapped_dek: bytes) -> int | None:
    """Extract the Transit key version `N` from a `vault:v{N}:...` wrapped DEK."""
    try:
        text = wrapped_dek.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if not _TRANSIT_CIPHERTEXT_RE.match(text):
        return None
    prefix = text.split(":", 2)[1]  # "v{N}"
    return int(prefix[1:])


class HashiCorpTransitKmsClient:
    """Production KMS client backed by HashiCorp Vault's Transit secrets engine."""

    def __init__(
        self,
        *,
        addr: str,
        token: str,
        env: str = "production",
        mount: str = "transit",
        namespace: str | None = None,
        timeout_seconds: float = 5.0,
        ca_cert_path: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        clean_addr = addr.strip().rstrip("/")
        if not clean_addr:
            raise VaultKeyProviderUnavailable("Vault Transit address is required")
        if env == "production" and not clean_addr.startswith("https://"):
            raise VaultKeyProviderUnavailable(
                "Vault Transit address must use https:// in production"
            )
        if not token or not token.strip():
            raise VaultKeyProviderUnavailable("Vault Transit token is required")
        if timeout_seconds <= 0:
            raise VaultKeyProviderUnavailable("Vault Transit timeout must be positive")

        self._addr = clean_addr
        self._token = token.strip()
        self._mount = _validate_mount(mount)
        self._namespace = namespace.strip() if namespace and namespace.strip() else None
        self._timeout = timeout_seconds
        self._verify: bool | str = (
            ca_cert_path.strip() if ca_cert_path and ca_cert_path.strip() else True
        )
        self._transport = transport

    def _headers(self) -> dict[str, str]:
        headers = {
            "X-Vault-Token": self._token,
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        if self._namespace:
            headers["X-Vault-Namespace"] = self._namespace
        return headers

    def _client(self) -> httpx.Client:
        kwargs: dict[str, Any] = {
            "timeout": self._timeout,
            "verify": self._verify,
            "headers": self._headers(),
        }
        if self._transport is not None:
            kwargs["transport"] = self._transport
        return httpx.Client(**kwargs)

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        url = f"{self._addr}{path}"
        try:
            with self._client() as client:
                resp = client.post(url, json=payload)
        except (httpx.TimeoutException, httpx.ConnectError, httpx.HTTPError) as exc:
            raise VaultKeyProviderUnavailable("Vault Transit KMS request failed") from exc

        if resp.status_code in (401, 403):
            raise VaultKeyProviderUnavailable("Vault Transit KMS authentication failed")
        if resp.status_code >= 500:
            raise VaultKeyProviderUnavailable("Vault Transit KMS is unavailable")
        if resp.status_code >= 400:
            raise VaultCryptoError("Vault Transit KMS rejected cryptographic request")

        try:
            body = resp.json()
        except ValueError as exc:
            raise VaultKeyProviderUnavailable(
                "Vault Transit KMS returned non-JSON response"
            ) from exc
        if not isinstance(body, dict):
            raise VaultKeyProviderUnavailable("Vault Transit KMS returned invalid response shape")
        return body

    def wrap(self, *, key_id: str, plaintext_dek: bytes, context: dict[str, str]) -> bytes:
        if len(plaintext_dek) != DEK_BYTES:
            raise VaultCryptoError("invalid DEK length")
        clean_key = _validate_key_id(key_id)
        payload = {
            "plaintext": base64.b64encode(plaintext_dek).decode("ascii"),
            "context": _encode_context(context),
        }
        body = self._post(f"/v1/{self._mount}/encrypt/{clean_key}", payload)
        data = body.get("data")
        if not isinstance(data, dict):
            raise VaultKeyProviderUnavailable("Vault Transit encrypt response missing data object")
        ciphertext = data.get("ciphertext")
        if not isinstance(ciphertext, str) or not _TRANSIT_CIPHERTEXT_RE.match(ciphertext):
            raise VaultKeyProviderUnavailable(
                "Vault Transit encrypt response returned invalid ciphertext"
            )
        return ciphertext.encode("utf-8")

    def unwrap(self, *, key_id: str, wrapped_dek: bytes, context: dict[str, str]) -> bytes:
        clean_key = _validate_key_id(key_id)
        try:
            ciphertext = wrapped_dek.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise VaultCryptoError("malformed wrapped DEK encoding") from exc
        if not _TRANSIT_CIPHERTEXT_RE.match(ciphertext):
            raise VaultCryptoError("malformed Transit ciphertext")

        payload = {
            "ciphertext": ciphertext,
            "context": _encode_context(context),
        }
        body = self._post(f"/v1/{self._mount}/decrypt/{clean_key}", payload)
        data = body.get("data")
        if not isinstance(data, dict):
            raise VaultKeyProviderUnavailable("Vault Transit decrypt response missing data object")
        b64_plain = data.get("plaintext")
        if not isinstance(b64_plain, str) or not b64_plain:
            raise VaultKeyProviderUnavailable("Vault Transit decrypt response missing plaintext")
        try:
            dek = base64.b64decode(b64_plain, validate=True)
        except Exception as exc:
            raise VaultKeyProviderUnavailable(
                "Vault Transit decrypt returned invalid base64"
            ) from exc
        if len(dek) != DEK_BYTES:
            raise VaultCryptoError("unwrapped DEK has invalid length")
        return dek

    def rotate_key(self, *, key_id: str) -> None:
        """Trigger Transit key version rotation (`vault:vN` -> `vault:v(N+1)`)."""
        clean_key = _validate_key_id(key_id)
        url = f"{self._addr}/v1/{self._mount}/keys/{clean_key}/rotate"
        try:
            with self._client() as client:
                resp = client.post(url, json={})
        except (httpx.TimeoutException, httpx.ConnectError, httpx.HTTPError) as exc:
            raise VaultKeyProviderUnavailable("Vault Transit key rotation failed") from exc
        if resp.status_code in (401, 403):
            raise VaultKeyProviderUnavailable("Vault Transit KMS authentication failed")
        if resp.status_code >= 400:
            raise VaultKeyProviderUnavailable("Vault Transit key rotation rejected")
