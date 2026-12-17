import pytest
from pydantic import ValidationError

from trust.shared.settings import Settings

GOOD_PROD = {
    "env": "production",
    "database_url": "postgresql+psycopg://u:realpw@db/trust",
    "migration_database_url": "postgresql+psycopg://o:realpw@db/trust",
    "rabbitmq_url": "amqp://u:realpw@mq/",
    "s3_secret_key": "realsecretvalue",
    "cors_origins": "https://trust.example.com",
    "allowed_hosts": "trust.example.com",
    "app_base_url": "https://trust.example.com",
    "jwt_private_key_pem": "placeholder-not-parsed-by-settings",
    "vault_kms_provider": "hashicorp_transit",
    "vault_kms_key_id": "kms-key-prod-1",
    "vault_transit_addr": "https://vault.internal:8200",
    "require_email_verification": True,
    "cookie_secure": True,
    "hash_pepper": "real-pepper-value",
    "signature_webhook_secret": "real-webhook-secret",
    "malware_scanner": "clamav",
    "clamav_host": "clamav.internal",
    "mailer_backend": "smtp",
    "smtp_host": "smtp.example.com",
}


def test_development_defaults_are_valid() -> None:
    s = Settings(_env_file=None)
    assert s.env == "development"
    assert s.docs_enabled is True


def test_production_accepts_real_values_and_disables_docs() -> None:
    s = Settings(_env_file=None, **GOOD_PROD)
    assert s.docs_enabled is False


def test_production_rejects_placeholder_credentials() -> None:
    bad = {
        **GOOD_PROD,
        "database_url": "postgresql+psycopg://u:change-me-local-app@db/trust",
    }
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **bad)


def test_production_requires_real_malware_scanner() -> None:
    with pytest.raises(ValidationError, match="TRUST_MALWARE_SCANNER"):
        Settings(_env_file=None, **{**GOOD_PROD, "malware_scanner": "signature"})


def test_production_rejects_http_cors_origin() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{**GOOD_PROD, "cors_origins": "http://trust.example.com"})


def test_wildcard_cors_rejected_outside_development() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, env="test", cors_origins="*")


def test_secrets_are_not_exposed_in_repr() -> None:
    s = Settings(_env_file=None)
    assert "change-me" not in repr(s)


@pytest.mark.parametrize(
    "override",
    [
        {"jwt_private_key_pem": None},
        {"app_base_url": "http://localhost:5173"},
        {"require_email_verification": False},
        {"cookie_secure": False},
        {"mailer_backend": "file"},
        {"mailer_backend": "log"},
    ],
)
def test_production_identity_guards(override: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{**GOOD_PROD, **override})


def test_production_rejects_wildcard_allowed_hosts() -> None:
    with pytest.raises(ValidationError, match="TRUST_ALLOWED_HOSTS"):
        Settings(_env_file=None, **{**GOOD_PROD, "allowed_hosts": "*"})


def test_production_requires_vault_kms_provider() -> None:
    with pytest.raises(ValidationError, match="TRUST_VAULT_KMS_PROVIDER"):
        Settings(_env_file=None, **{**GOOD_PROD, "vault_kms_provider": "none"})


def test_production_requires_vault_kms_key_id() -> None:
    with pytest.raises(ValidationError, match="TRUST_VAULT_KMS_KEY_ID"):
        Settings(_env_file=None, **{**GOOD_PROD, "vault_kms_key_id": None})


def test_production_requires_vault_transit_addr() -> None:
    with pytest.raises(ValidationError, match="TRUST_VAULT_TRANSIT_ADDR"):
        Settings(_env_file=None, **{**GOOD_PROD, "vault_transit_addr": None})


def test_production_rejects_placeholder_pepper() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{**GOOD_PROD, "hash_pepper": "change-me-local-pepper"})


def test_production_rejects_placeholder_signature_secret() -> None:
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            **{
                **GOOD_PROD,
                "signature_webhook_secret": "change-me-local-signature-secret",
            },
        )


def test_smtp_mailer_requires_host_and_builds() -> None:
    from trust.platform.identity.mailer import SmtpMailer, build_mailer

    with pytest.raises(ValidationError, match="TRUST_SMTP_HOST"):
        Settings(_env_file=None, mailer_backend="smtp", smtp_host=None)

    m = build_mailer("smtp", "unused", smtp_host="smtp.example.com", smtp_port=587)
    assert isinstance(m, SmtpMailer)
