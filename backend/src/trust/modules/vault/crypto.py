"""Step 17.2: Vault envelope encryption (AES-256-GCM + AAD) and VaultKeyProvider abstraction.

Security notes:
- Plaintext secrets are encrypted with a fresh per-item 32-byte DEK and explicit 12-byte nonce.
- AES-256-GCM AAD is canonically bound to `v1|{tenant_id}|{vault_item_id}|{enc_version}` so
  ciphertext, nonces, and wrapped DEKs cannot be substituted across tenants or items.
- Memory-zeroization limitation: CPython `bytes` objects are immutable and garbage-collected rather
  than guaranteed wiped on drop. This module avoids global/module caches, minimizes plaintext and
  DEK lifetimes to local scopes, and zeros temporary `bytearray` buffers where practical.
"""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass
from typing import Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from trust.shared.errors import DomainError, ValidationFailed
from trust.shared.settings import Settings

ENC_VERSION_V1 = 1
SUPPORTED_ENC_VERSIONS = frozenset({ENC_VERSION_V1})
DEK_BYTES = 32
NONCE_BYTES = 12
GCM_TAG_BYTES = 16
MAX_SECRET_BYTES = 16_384


class VaultCryptoError(DomainError):
    status = 500
    code = "VAULT_CRYPTO_ERROR"
    title = "Vault cryptographic operation failed"


class VaultKeyProviderUnavailable(DomainError):
    status = 503
    code = "VAULT_KEY_PROVIDER_UNAVAILABLE"
    title = "Vault key provider is unavailable"


class VaultKeyProvider(Protocol):
    """Abstraction for wrapping and unwrapping per-item DEKs with a tenant-scoped KEK."""

    def active_key_ref(self, tenant_id: uuid.UUID) -> str: ...

    def wrap_dek(self, tenant_id: uuid.UUID, key_ref: str, dek: bytes) -> bytes: ...

    def unwrap_dek(self, tenant_id: uuid.UUID, key_ref: str, wrapped_dek: bytes) -> bytes: ...


class KmsClientProtocol(Protocol):
    """Minimal KMS/HSM client interface for production DEK wrapping."""

    def wrap(self, *, key_id: str, plaintext_dek: bytes, context: dict[str, str]) -> bytes: ...

    def unwrap(self, *, key_id: str, wrapped_dek: bytes, context: dict[str, str]) -> bytes: ...


class EnvVaultKeyProvider:
    """Development/test-only key provider using environment-configured key material.

    Refuses to instantiate in `production` to prevent accidental fallback to local keys.
    """

    def __init__(
        self,
        *,
        env: str,
        master_key: str,
        active_ref: str = "env:v1",
        kek_versions: dict[str, str] | None = None,
    ) -> None:
        if env == "production":
            raise RuntimeError("EnvVaultKeyProvider is forbidden in production")
        if not master_key or not active_ref.strip():
            raise VaultKeyProviderUnavailable("vault environment key configuration is incomplete")
        self._active_ref = active_ref.strip()
        self._versions: dict[str, str] = {self._active_ref: master_key}
        if kek_versions:
            self._versions.update(kek_versions)

    def active_key_ref(self, tenant_id: uuid.UUID) -> str:
        _ = tenant_id
        return self._active_ref

    def _derive_kek(self, tenant_id: uuid.UUID, key_ref: str) -> bytes:
        seed = self._versions.get(key_ref)
        if not seed:
            raise VaultCryptoError("vault key reference is not available")
        hkdf = HKDF(
            algorithm=hashes.SHA256(),
            length=DEK_BYTES,
            salt=b"rooman-trust-vault-kek-v1",
            info=f"{tenant_id}|{key_ref}".encode(),
        )
        return hkdf.derive(seed.encode("utf-8"))

    def wrap_dek(self, tenant_id: uuid.UUID, key_ref: str, dek: bytes) -> bytes:
        if len(dek) != DEK_BYTES:
            raise VaultCryptoError("invalid DEK length")
        kek = self._derive_kek(tenant_id, key_ref)
        wrap_nonce = os.urandom(NONCE_BYTES)
        aad = f"{tenant_id}|{key_ref}".encode()
        wrapped = AESGCM(kek).encrypt(wrap_nonce, dek, aad)
        return wrap_nonce + wrapped

    def unwrap_dek(self, tenant_id: uuid.UUID, key_ref: str, wrapped_dek: bytes) -> bytes:
        if len(wrapped_dek) < NONCE_BYTES + DEK_BYTES + GCM_TAG_BYTES:
            raise VaultCryptoError("malformed wrapped DEK")
        kek = self._derive_kek(tenant_id, key_ref)
        wrap_nonce = wrapped_dek[:NONCE_BYTES]
        ct = wrapped_dek[NONCE_BYTES:]
        aad = f"{tenant_id}|{key_ref}".encode()
        try:
            dek = AESGCM(kek).decrypt(wrap_nonce, ct, aad)
        except InvalidTag as exc:
            raise VaultCryptoError("vault key unwrap failed") from exc
        if len(dek) != DEK_BYTES:
            raise VaultCryptoError("unwrapped DEK has invalid length")
        return dek


class KmsVaultKeyProvider:
    """Production KMS/HSM-backed key provider (fails closed until a KMS client is wired)."""

    def __init__(
        self,
        *,
        key_id: str | None,
        client: KmsClientProtocol | None = None,
    ) -> None:
        self._key_id = key_id.strip() if key_id else None
        self._client = client

    def _require_ready(self) -> tuple[str, KmsClientProtocol]:
        if not self._key_id or self._client is None:
            raise VaultKeyProviderUnavailable("production KMS key provider is not configured")
        return self._key_id, self._client

    def active_key_ref(self, tenant_id: uuid.UUID) -> str:
        _ = tenant_id
        key_id, _ = self._require_ready()
        return f"kms:{key_id}"

    def wrap_dek(self, tenant_id: uuid.UUID, key_ref: str, dek: bytes) -> bytes:
        if len(dek) != DEK_BYTES:
            raise VaultCryptoError("invalid DEK length")
        key_id, client = self._require_ready()
        try:
            return client.wrap(
                key_id=key_id,
                plaintext_dek=dek,
                context={"tenant_id": str(tenant_id), "key_ref": key_ref},
            )
        except VaultCryptoError:
            raise
        except Exception as exc:
            raise VaultKeyProviderUnavailable("KMS wrap failed") from exc

    def unwrap_dek(self, tenant_id: uuid.UUID, key_ref: str, wrapped_dek: bytes) -> bytes:
        if len(wrapped_dek) < GCM_TAG_BYTES:
            raise VaultCryptoError("malformed wrapped DEK")
        active_key_id, client = self._require_ready()
        target_key_id = (
            key_ref.removeprefix("kms:") if key_ref.startswith("kms:") else active_key_id
        )
        try:
            dek = client.unwrap(
                key_id=target_key_id,
                wrapped_dek=wrapped_dek,
                context={"tenant_id": str(tenant_id), "key_ref": key_ref},
            )
        except VaultCryptoError:
            raise
        except Exception as exc:
            raise VaultKeyProviderUnavailable("KMS unwrap failed") from exc
        if len(dek) != DEK_BYTES:
            raise VaultCryptoError("unwrapped DEK has invalid length")
        return dek


def build_vault_key_provider(settings: Settings) -> VaultKeyProvider:
    """Construct the environment-appropriate VaultKeyProvider without production fallback."""
    if settings.env == "production":
        if settings.vault_kms_provider == "hashicorp_transit":
            from trust.modules.vault.kms_transit import HashiCorpTransitKmsClient

            if (
                not settings.vault_kms_key_id
                or not settings.vault_transit_addr
                or settings.vault_transit_token is None
            ):
                raise VaultKeyProviderUnavailable(
                    "HashiCorp Vault Transit requires TRUST_VAULT_KMS_KEY_ID, "
                    "TRUST_VAULT_TRANSIT_ADDR, and TRUST_VAULT_TRANSIT_TOKEN"
                )
            client = HashiCorpTransitKmsClient(
                addr=settings.vault_transit_addr,
                token=settings.vault_transit_token.get_secret_value(),
                env=settings.env,
                mount=settings.vault_transit_mount,
                namespace=settings.vault_transit_namespace,
                timeout_seconds=settings.vault_transit_timeout_seconds,
                ca_cert_path=settings.vault_transit_ca_cert,
            )
            return KmsVaultKeyProvider(key_id=settings.vault_kms_key_id, client=client)
        return KmsVaultKeyProvider(key_id=settings.vault_kms_key_id, client=None)

    kek_versions: dict[str, str] | None = None
    if settings.vault_kek_versions is not None:
        raw = settings.vault_kek_versions.get_secret_value().strip()
        if raw:
            parsed = json.loads(raw)
            if not isinstance(parsed, dict) or not all(
                isinstance(k, str) and isinstance(v, str) for k, v in parsed.items()
            ):
                raise VaultKeyProviderUnavailable("invalid vault_kek_versions configuration")
            kek_versions = parsed

    return EnvVaultKeyProvider(
        env=settings.env,
        master_key=settings.vault_master_key.get_secret_value(),
        active_ref=settings.vault_active_key_ref,
        kek_versions=kek_versions,
    )


@dataclass(frozen=True)
class EncryptedPayload:
    enc_version: int
    nonce: bytes
    ciphertext: bytes
    wrapped_dek: bytes
    key_ref: str


def build_item_aad(tenant_id: uuid.UUID, item_id: uuid.UUID, enc_version: int) -> bytes:
    """Canonical Associated Authenticated Data binding ciphertext to tenant, item, and version."""
    if enc_version not in SUPPORTED_ENC_VERSIONS:
        raise VaultCryptoError(f"unsupported encryption version {enc_version}")
    return f"v1|{tenant_id}|{item_id}|{enc_version}".encode()


def encrypt_secret(
    provider: VaultKeyProvider,
    *,
    tenant_id: uuid.UUID,
    item_id: uuid.UUID,
    plaintext: bytes,
    enc_version: int = ENC_VERSION_V1,
) -> EncryptedPayload:
    """Encrypt `plaintext` with a fresh DEK and 12-byte nonce bound via canonical AAD."""
    if not plaintext:
        raise ValidationFailed("secret payload cannot be empty")
    if len(plaintext) > MAX_SECRET_BYTES:
        raise ValidationFailed(f"secret payload exceeds {MAX_SECRET_BYTES} bytes")

    aad = build_item_aad(tenant_id, item_id, enc_version)
    key_ref = provider.active_key_ref(tenant_id)
    dek_buf = bytearray(os.urandom(DEK_BYTES))
    try:
        dek = bytes(dek_buf)
        nonce = os.urandom(NONCE_BYTES)
        ciphertext = AESGCM(dek).encrypt(nonce, plaintext, aad)
        wrapped_dek = provider.wrap_dek(tenant_id, key_ref, dek)
        return EncryptedPayload(
            enc_version=enc_version,
            nonce=nonce,
            ciphertext=ciphertext,
            wrapped_dek=wrapped_dek,
            key_ref=key_ref,
        )
    finally:
        for idx in range(len(dek_buf)):
            dek_buf[idx] = 0


def decrypt_secret(
    provider: VaultKeyProvider,
    *,
    tenant_id: uuid.UUID,
    item_id: uuid.UUID,
    enc_version: int,
    nonce: bytes,
    ciphertext: bytes,
    wrapped_dek: bytes,
    key_ref: str,
) -> bytes:
    """Unwrap DEK via `key_ref` and decrypt `ciphertext` verifying AAD and GCM tag."""
    aad = build_item_aad(tenant_id, item_id, enc_version)
    if len(nonce) != NONCE_BYTES:
        raise VaultCryptoError("malformed nonce")
    if len(ciphertext) < GCM_TAG_BYTES:
        raise VaultCryptoError("malformed ciphertext")
    if len(wrapped_dek) < GCM_TAG_BYTES:
        raise VaultCryptoError("malformed wrapped DEK")
    if not key_ref or not key_ref.strip():
        raise VaultCryptoError("missing key reference")

    dek = provider.unwrap_dek(tenant_id, key_ref, wrapped_dek)
    try:
        return AESGCM(dek).decrypt(nonce, ciphertext, aad)
    except InvalidTag as exc:
        raise VaultCryptoError("vault decryption failed") from exc
