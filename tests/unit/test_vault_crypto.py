"""Step 17.2 unit tests: Vault envelope encryption, AAD binding, key rotation, and fail-closed KMS."""

from __future__ import annotations

import logging
import uuid

import pytest

from trust.modules.vault.crypto import (
    DEK_BYTES,
    ENC_VERSION_V1,
    MAX_SECRET_BYTES,
    NONCE_BYTES,
    EnvVaultKeyProvider,
    KmsVaultKeyProvider,
    VaultCryptoError,
    VaultKeyProviderUnavailable,
    build_vault_key_provider,
    decrypt_secret,
    encrypt_secret,
)
from trust.shared.errors import ValidationFailed
from trust.shared.logging import JsonFormatter, redact
from trust.shared.settings import Settings


def _dev_provider(
    *, active_ref: str = "env:v1", versions: dict[str, str] | None = None
) -> EnvVaultKeyProvider:
    return EnvVaultKeyProvider(
        env="test",
        master_key="unit-test-master-key-seed",
        active_ref=active_ref,
        kek_versions=versions,
    )


def test_aes_gcm_round_trip_and_unique_deks_nonces() -> None:
    provider = _dev_provider()
    tid = uuid.uuid4()
    item_id = uuid.uuid4()
    secret = b'{"api_key":"sk_live_super_secret"}'

    p1 = encrypt_secret(provider, tenant_id=tid, item_id=item_id, plaintext=secret)
    p2 = encrypt_secret(provider, tenant_id=tid, item_id=item_id, plaintext=secret)

    assert p1.enc_version == ENC_VERSION_V1
    assert p1.key_ref == "env:v1"
    assert len(p1.nonce) == NONCE_BYTES
    assert p1.nonce != p2.nonce
    assert p1.wrapped_dek != p2.wrapped_dek
    assert p1.ciphertext != p2.ciphertext
    assert secret not in p1.ciphertext

    out1 = decrypt_secret(
        provider,
        tenant_id=tid,
        item_id=item_id,
        enc_version=p1.enc_version,
        nonce=p1.nonce,
        ciphertext=p1.ciphertext,
        wrapped_dek=p1.wrapped_dek,
        key_ref=p1.key_ref,
    )
    assert out1 == secret


def test_aad_tampering_across_tenants_items_and_versions_fails() -> None:
    provider = _dev_provider()
    tid_a = uuid.uuid4()
    tid_b = uuid.uuid4()
    item_1 = uuid.uuid4()
    item_2 = uuid.uuid4()
    enc = encrypt_secret(provider, tenant_id=tid_a, item_id=item_1, plaintext=b"top-secret")

    # Cross-tenant substitution
    with pytest.raises(VaultCryptoError):
        decrypt_secret(
            provider,
            tenant_id=tid_b,
            item_id=item_1,
            enc_version=enc.enc_version,
            nonce=enc.nonce,
            ciphertext=enc.ciphertext,
            wrapped_dek=enc.wrapped_dek,
            key_ref=enc.key_ref,
        )

    # Cross-item substitution within same tenant
    with pytest.raises(VaultCryptoError):
        decrypt_secret(
            provider,
            tenant_id=tid_a,
            item_id=item_2,
            enc_version=enc.enc_version,
            nonce=enc.nonce,
            ciphertext=enc.ciphertext,
            wrapped_dek=enc.wrapped_dek,
            key_ref=enc.key_ref,
        )

    # Unsupported / tampered encryption version
    with pytest.raises(VaultCryptoError, match="unsupported encryption version"):
        decrypt_secret(
            provider,
            tenant_id=tid_a,
            item_id=item_1,
            enc_version=99,
            nonce=enc.nonce,
            ciphertext=enc.ciphertext,
            wrapped_dek=enc.wrapped_dek,
            key_ref=enc.key_ref,
        )


def test_ciphertext_tag_and_wrapped_dek_tampering_fail_closed() -> None:
    provider = _dev_provider()
    tid = uuid.uuid4()
    item_id = uuid.uuid4()
    enc = encrypt_secret(provider, tenant_id=tid, item_id=item_id, plaintext=b"secret-value")

    tampered_ct = bytearray(enc.ciphertext)
    tampered_ct[-1] ^= 0xFF
    with pytest.raises(VaultCryptoError, match="vault decryption failed"):
        decrypt_secret(
            provider,
            tenant_id=tid,
            item_id=item_id,
            enc_version=enc.enc_version,
            nonce=enc.nonce,
            ciphertext=bytes(tampered_ct),
            wrapped_dek=enc.wrapped_dek,
            key_ref=enc.key_ref,
        )

    tampered_dek = bytearray(enc.wrapped_dek)
    tampered_dek[-1] ^= 0xFF
    with pytest.raises(VaultCryptoError, match="vault key unwrap failed"):
        decrypt_secret(
            provider,
            tenant_id=tid,
            item_id=item_id,
            enc_version=enc.enc_version,
            nonce=enc.nonce,
            ciphertext=enc.ciphertext,
            wrapped_dek=bytes(tampered_dek),
            key_ref=enc.key_ref,
        )


def test_key_rotation_and_wrong_key_ref() -> None:
    tid = uuid.uuid4()
    item_id = uuid.uuid4()
    p_v1 = _dev_provider(active_ref="env:v1", versions={"env:v1": "seed-v1"})
    enc_v1 = encrypt_secret(p_v1, tenant_id=tid, item_id=item_id, plaintext=b"legacy-secret")

    # Wrong key reference fails
    with pytest.raises(VaultCryptoError, match="key reference"):
        decrypt_secret(
            p_v1,
            tenant_id=tid,
            item_id=item_id,
            enc_version=enc_v1.enc_version,
            nonce=enc_v1.nonce,
            ciphertext=enc_v1.ciphertext,
            wrapped_dek=enc_v1.wrapped_dek,
            key_ref="env:v999",
        )

    # Rotated provider with env:v2 active still decrypts env:v1 items
    p_v2 = _dev_provider(
        active_ref="env:v2",
        versions={"env:v1": "seed-v1", "env:v2": "seed-v2"},
    )
    assert p_v2.active_key_ref(tid) == "env:v2"
    assert (
        decrypt_secret(
            p_v2,
            tenant_id=tid,
            item_id=item_id,
            enc_version=enc_v1.enc_version,
            nonce=enc_v1.nonce,
            ciphertext=enc_v1.ciphertext,
            wrapped_dek=enc_v1.wrapped_dek,
            key_ref=enc_v1.key_ref,
        )
        == b"legacy-secret"
    )


def test_production_refuses_env_provider_and_fails_closed_without_kms() -> None:
    with pytest.raises(RuntimeError, match="forbidden in production"):
        EnvVaultKeyProvider(env="production", master_key="nope")

    prod_settings = Settings(
        _env_file=None,
        env="production",
        database_url="postgresql+psycopg://u:realpw@db/trust",
        migration_database_url="postgresql+psycopg://o:realpw@db/trust",
        rabbitmq_url="amqp://u:realpw@mq/",
        s3_secret_key="realsecretvalue",
        cors_origins="https://trust.example.com",
        allowed_hosts="trust.example.com",
        app_base_url="https://trust.example.com",
        jwt_private_key_pem="placeholder-not-parsed-by-settings",
        vault_kms_provider="hashicorp_transit",
        vault_kms_key_id="kms-key-prod-1",
        vault_transit_addr="https://vault.internal:8200",
        vault_transit_token="hvs.prod-token",
        require_email_verification=True,
        cookie_secure=True,
        hash_pepper="real-pepper-value",
        signature_webhook_secret="real-webhook-secret",
        malware_scanner="clamav",
        clamav_host="clamav.internal",
        mailer_backend="smtp",
        smtp_host="smtp.internal",
        smtp_from_address="noreply@trust.example.com",
    )
    provider = build_vault_key_provider(prod_settings)
    assert isinstance(provider, KmsVaultKeyProvider)
    # active_key_ref is a local operation (no Vault call) and succeeds when configured.
    ref = provider.active_key_ref(uuid.uuid4())
    assert ref == f"kms:{prod_settings.vault_kms_key_id}"
    # Encrypt actually calls Vault Transit and fails closed when unreachable.
    with pytest.raises(VaultKeyProviderUnavailable):
        encrypt_secret(provider, tenant_id=uuid.uuid4(), item_id=uuid.uuid4(), plaintext=b"x")


def test_malformed_inputs_and_payload_size_bounds() -> None:
    provider = _dev_provider()
    tid = uuid.uuid4()
    item_id = uuid.uuid4()

    with pytest.raises(ValidationFailed, match="empty"):
        encrypt_secret(provider, tenant_id=tid, item_id=item_id, plaintext=b"")
    with pytest.raises(ValidationFailed, match="exceeds"):
        encrypt_secret(
            provider, tenant_id=tid, item_id=item_id, plaintext=b"a" * (MAX_SECRET_BYTES + 1)
        )
    with pytest.raises(VaultCryptoError, match="DEK length"):
        provider.wrap_dek(tid, "env:v1", b"short")
    with pytest.raises(VaultCryptoError, match="malformed wrapped DEK"):
        provider.unwrap_dek(tid, "env:v1", b"short")
    with pytest.raises(VaultCryptoError, match="malformed nonce"):
        decrypt_secret(
            provider,
            tenant_id=tid,
            item_id=item_id,
            enc_version=1,
            nonce=b"bad",
            ciphertext=b"x" * 32,
            wrapped_dek=b"y" * (NONCE_BYTES + DEK_BYTES + 16),
            key_ref="env:v1",
        )


def test_no_secret_material_in_logs_or_crypto_errors() -> None:
    provider = _dev_provider()
    tid = uuid.uuid4()
    item_id = uuid.uuid4()
    secret = b"my-ultra-secret-password-98765"
    enc = encrypt_secret(provider, tenant_id=tid, item_id=item_id, plaintext=secret)

    with pytest.raises(VaultCryptoError) as exc_info:
        decrypt_secret(
            provider,
            tenant_id=uuid.uuid4(),
            item_id=item_id,
            enc_version=enc.enc_version,
            nonce=enc.nonce,
            ciphertext=enc.ciphertext,
            wrapped_dek=enc.wrapped_dek,
            key_ref=enc.key_ref,
        )
    assert secret.decode() not in str(exc_info.value)

    redacted = redact(
        {
            "dek": "raw-dek",
            "wrapped_dek": "raw-wrapped",
            "ciphertext": "raw-ct",
            "plaintext": secret.decode(),
            "vault_master_key": "master",
            "name": "stripe-key",
        }
    )
    assert redacted == {
        "dek": "[REDACTED]",
        "wrapped_dek": "[REDACTED]",
        "ciphertext": "[REDACTED]",
        "plaintext": "[REDACTED]",
        "vault_master_key": "[REDACTED]",
        "name": "stripe-key",
    }
    rec = logging.LogRecord("vault", logging.INFO, __file__, 1, "op", (), None)
    rec.ctx = {"plaintext": secret.decode(), "item_id": str(item_id)}
    formatted = JsonFormatter().format(rec)
    assert secret.decode() not in formatted
