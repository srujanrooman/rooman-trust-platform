"""Backwards-compatible re-export of shared Vault envelope encryption primitives."""

from __future__ import annotations

from trust.shared.vault_crypto import (
    DEK_BYTES,
    ENC_VERSION_V1,
    GCM_TAG_BYTES,
    MAX_SECRET_BYTES,
    NONCE_BYTES,
    SUPPORTED_ENC_VERSIONS,
    EncryptedPayload,
    EnvVaultKeyProvider,
    KmsClientProtocol,
    KmsVaultKeyProvider,
    VaultCryptoError,
    VaultKeyProvider,
    VaultKeyProviderUnavailable,
    build_item_aad,
    build_vault_key_provider,
    decrypt_secret,
    encrypt_secret,
)

__all__ = [
    "DEK_BYTES",
    "ENC_VERSION_V1",
    "GCM_TAG_BYTES",
    "MAX_SECRET_BYTES",
    "NONCE_BYTES",
    "SUPPORTED_ENC_VERSIONS",
    "EncryptedPayload",
    "EnvVaultKeyProvider",
    "KmsClientProtocol",
    "KmsVaultKeyProvider",
    "VaultCryptoError",
    "VaultKeyProvider",
    "VaultKeyProviderUnavailable",
    "build_item_aad",
    "build_vault_key_provider",
    "decrypt_secret",
    "encrypt_secret",
]
