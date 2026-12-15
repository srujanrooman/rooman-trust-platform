"""Unit and security tests for HashiCorp Vault Transit KMS adapter (mocked HTTP)."""

from __future__ import annotations

import base64
import json
import uuid

import httpx
import pytest

from trust.modules.vault.crypto import (
    DEK_BYTES,
    KmsVaultKeyProvider,
    VaultCryptoError,
    VaultKeyProviderUnavailable,
    build_vault_key_provider,
    decrypt_secret,
    encrypt_secret,
)
from trust.modules.vault.kms_transit import (
    HashiCorpTransitKmsClient,
    parse_transit_key_version,
)
from trust.shared.settings import Settings


class _MockTransitVault:
    """In-memory Transit simulator backing httpx.MockTransport."""

    def __init__(self) -> None:
        self.version = 1
        self.last_headers: dict[str, str] = {}
        self.store: dict[str, tuple[str, bytes, str]] = {}  # ciphertext -> (key_id, dek, ctx)

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.last_headers = dict(request.headers)
        path = request.url.path
        if path.startswith("/v1/transit/encrypt/"):
            key_id = path.rsplit("/", 1)[-1]
            body = json.loads(request.content.decode("utf-8"))
            dek = base64.b64decode(body["plaintext"])
            ctx = body["context"]
            token_id = base64.b64encode(f"{key_id}:{ctx}".encode()).decode("ascii")
            ct = f"vault:v{self.version}:{token_id}"
            self.store[ct] = (key_id, dek, ctx)
            return httpx.Response(200, json={"data": {"ciphertext": ct}})

        if path.startswith("/v1/transit/decrypt/"):
            key_id = path.rsplit("/", 1)[-1]
            body = json.loads(request.content.decode("utf-8"))
            ct = body["ciphertext"]
            ctx = body["context"]
            entry = self.store.get(ct)
            if entry is None or entry[0] != key_id or entry[2] != ctx:
                return httpx.Response(400, json={"errors": ["invalid ciphertext or context"]})
            return httpx.Response(
                200,
                json={"data": {"plaintext": base64.b64encode(entry[1]).decode("ascii")}},
            )

        if path.endswith("/rotate"):
            self.version += 1
            return httpx.Response(204)

        return httpx.Response(404)


def test_transit_wrap_unwrap_and_key_rotation() -> None:
    sim = _MockTransitVault()
    client = HashiCorpTransitKmsClient(
        addr="https://vault.internal:8200",
        token="hvs.secret-token-never-logged",
        env="production",
        namespace="rooman-prod",
        transport=httpx.MockTransport(sim.handler),
    )
    provider = KmsVaultKeyProvider(key_id="rooman-vault-key", client=client)

    tenant_id = uuid.uuid4()
    item_id = uuid.uuid4()
    bundle_v1 = encrypt_secret(
        provider,
        tenant_id=tenant_id,
        item_id=item_id,
        plaintext=b"super-sensitive-api-key",
    )
    assert bundle_v1.key_ref == "kms:rooman-vault-key"
    assert parse_transit_key_version(bundle_v1.wrapped_dek) == 1
    assert sim.last_headers.get("x-vault-token") == "hvs.secret-token-never-logged"
    assert sim.last_headers.get("x-vault-namespace") == "rooman-prod"
    assert b"super-sensitive-api-key" not in bundle_v1.ciphertext

    # Rotate Transit key version to v2; v1 ciphertexts must still decrypt.
    client.rotate_key(key_id="rooman-vault-key")
    assert (
        decrypt_secret(
            provider,
            tenant_id=tenant_id,
            item_id=item_id,
            enc_version=bundle_v1.enc_version,
            nonce=bundle_v1.nonce,
            ciphertext=bundle_v1.ciphertext,
            wrapped_dek=bundle_v1.wrapped_dek,
            key_ref=bundle_v1.key_ref,
        )
        == b"super-sensitive-api-key"
    )

    bundle_v2 = encrypt_secret(
        provider,
        tenant_id=tenant_id,
        item_id=item_id,
        plaintext=b"rotated-secret",
    )
    assert parse_transit_key_version(bundle_v2.wrapped_dek) == 2
    assert (
        decrypt_secret(
            provider,
            tenant_id=tenant_id,
            item_id=item_id,
            enc_version=bundle_v2.enc_version,
            nonce=bundle_v2.nonce,
            ciphertext=bundle_v2.ciphertext,
            wrapped_dek=bundle_v2.wrapped_dek,
            key_ref=bundle_v2.key_ref,
        )
        == b"rotated-secret"
    )

    # Cross-tenant substitution must fail closed.
    with pytest.raises(VaultCryptoError):
        decrypt_secret(
            provider,
            tenant_id=uuid.uuid4(),
            item_id=item_id,
            enc_version=bundle_v1.enc_version,
            nonce=bundle_v1.nonce,
            ciphertext=bundle_v1.ciphertext,
            wrapped_dek=bundle_v1.wrapped_dek,
            key_ref=bundle_v1.key_ref,
        )


def test_transit_rejects_http_in_production_and_invalid_key_id() -> None:
    with pytest.raises(VaultKeyProviderUnavailable, match="https://"):
        HashiCorpTransitKmsClient(addr="http://vault.internal:8200", token="t", env="production")

    client = HashiCorpTransitKmsClient(
        addr="https://vault.internal:8200",
        token="t",
        env="production",
        transport=httpx.MockTransport(lambda _: httpx.Response(200)),
    )
    with pytest.raises(VaultCryptoError, match="invalid KMS key"):
        client.wrap(key_id="../evil/path", plaintext_dek=b"a" * DEK_BYTES, context={"t": "1"})


@pytest.mark.parametrize("status_code", [401, 403, 503])
def test_transit_auth_and_unavailable_fail_closed_without_leaking_token(
    status_code: int,
) -> None:
    secret_token = "hvs.top-secret-vault-token"
    client = HashiCorpTransitKmsClient(
        addr="https://vault.internal:8200",
        token=secret_token,
        env="production",
        transport=httpx.MockTransport(lambda _: httpx.Response(status_code)),
    )
    with pytest.raises(VaultKeyProviderUnavailable) as exc:
        client.wrap(key_id="k1", plaintext_dek=b"a" * DEK_BYTES, context={"t": "1"})
    assert secret_token not in str(exc.value)


def test_transit_timeout_and_malformed_response_fail_closed() -> None:
    def _timeout(_: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    t_client = HashiCorpTransitKmsClient(
        addr="https://vault.internal:8200",
        token="tok",
        env="production",
        transport=httpx.MockTransport(_timeout),
    )
    with pytest.raises(VaultKeyProviderUnavailable):
        t_client.wrap(key_id="k1", plaintext_dek=b"a" * DEK_BYTES, context={"t": "1"})

    bad_client = HashiCorpTransitKmsClient(
        addr="https://vault.internal:8200",
        token="tok",
        env="production",
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"data": {"ciphertext": "bad"}})
        ),
    )
    with pytest.raises(VaultKeyProviderUnavailable, match="invalid ciphertext"):
        bad_client.wrap(key_id="k1", plaintext_dek=b"a" * DEK_BYTES, context={"t": "1"})


def test_build_vault_key_provider_wires_hashicorp_transit_in_production() -> None:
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
        vault_kms_key_id="rooman-prod-key",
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
    assert provider.active_key_ref(uuid.uuid4()) == "kms:rooman-prod-key"
