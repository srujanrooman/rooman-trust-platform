"""Environment-based configuration (development / test / production)."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_PLACEHOLDER_MARKER = "change-me"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="TRUST_", env_file=".env", extra="ignore", case_sensitive=False
    )

    env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    allowed_hosts: str = "*"
    max_request_bytes: int = 1_048_576

    # Runtime (non-owner, RLS-enforced) and migration (owner) database URLs.
    database_url: SecretStr = Field(
        default=SecretStr("postgresql+psycopg://trust_app:change-me-local-app@127.0.0.1:5432/trust")
    )
    migration_database_url: SecretStr = Field(
        default=SecretStr(
            "postgresql+psycopg://trust_owner:change-me-local-owner@127.0.0.1:5432/trust"
        )
    )
    db_pool_size: int = 5
    db_max_overflow: int = 5

    rabbitmq_url: SecretStr = Field(
        default=SecretStr("amqp://trust:change-me-local-mq@127.0.0.1:5672/")
    )

    s3_endpoint_url: str = "http://127.0.0.1:9000"
    s3_access_key: SecretStr = Field(default=SecretStr("trust-minio"))
    s3_secret_key: SecretStr = Field(default=SecretStr("change-me-local-minio"))
    s3_bucket_quarantine: str = "trust-quarantine"
    s3_bucket_released: str = "trust-released"

    redis_url: str | None = None  # optional, never authoritative

    # --- API rate limiting ---
    rate_limit_enabled: bool = True
    rate_limit_requests: int = Field(default=100, ge=1, le=100000)
    rate_limit_window_seconds: int = Field(default=60, ge=1, le=86400)

    # --- AI action plans ---
    # A plan 'executing' with no heartbeat for this long is treated as orphaned and recovered.
    ai_plan_execution_timeout_seconds: int = Field(default=900, ge=60, le=86400)

    # --- Privacy deadline reminders ---
    # Comma-separated hours-before-deadline thresholds; an 'overdue' reminder is always sent too.
    privacy_reminder_hours: str = "24,4"

    # --- Identity / tokens (Step 13) ---
    jwt_issuer: str = "rooman-trust"
    jwt_audience: str = "rooman-trust-api"
    # PEM-encoded EC P-256 private key. Unset => ephemeral per-process key (non-production only).
    jwt_private_key_pem: SecretStr | None = None
    jwt_key_id: str = "trust-1"
    access_token_ttl_seconds: int = 900
    refresh_idle_ttl_seconds: int = 604_800
    refresh_absolute_ttl_seconds: int = 2_592_000
    invitation_ttl_seconds: int = 604_800
    password_reset_ttl_seconds: int = 1_800
    email_verification_ttl_seconds: int = 86_400
    require_email_verification: bool = False  # forced on in production
    password_min_length: int = 12
    lockout_threshold: int = 5
    lockout_seconds: int = 900
    cookie_secure: bool = False  # forced on in production
    oidc_trusted_issuers: str = "[]"  # JSON list: [{name, issuer, audience, jwks_uri}]
    mailer_backend: Literal["log", "file", "smtp"] = "log"
    mailer_file_dir: str = "data/dev-mailbox"
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_from_address: str = "no-reply@rooman-trust.local"
    smtp_use_tls: bool = True
    smtp_use_ssl: bool = False
    smtp_max_retries: int = Field(default=2, ge=0, le=5)
    app_base_url: str = "http://localhost:5173"

    # --- Vendor onboarding (Step 14) ---
    max_upload_bytes: int = 10_485_760
    malware_scanner: Literal["signature", "clamav"] = "signature"
    clamav_host: str | None = None
    clamav_port: int = Field(default=3310, ge=1, le=65535)
    clamav_timeout_seconds: float = Field(default=10.0, gt=0, le=120)
    # Keyed hash for tax-id duplicate detection. Production must set a real secret.
    hash_pepper: SecretStr = Field(default=SecretStr("change-me-local-pepper"))

    # --- Contracts & signature webhooks (Step 15) ---
    signature_provider: Literal["rooman_sign", "sandbox", "http_esign"] = "sandbox"
    # Shared HMAC secret for verifying inbound signature-provider webhooks (SEC-20).
    signature_webhook_secret: SecretStr = Field(
        default=SecretStr("change-me-local-signature-secret")
    )
    signature_webhook_max_age_seconds: int = 300

    # --- Vault (Step 17) ---
    # Local dev/test KEK derivation seed only. Production never uses EnvVaultKeyProvider.
    vault_master_key: SecretStr = Field(default=SecretStr("change-me-local-vault-master-key"))
    vault_active_key_ref: str = "env:v1"
    vault_kek_versions: SecretStr | None = None
    vault_kms_provider: Literal["none", "hashicorp_transit"] = "none"
    vault_kms_key_id: str | None = None
    vault_transit_addr: str | None = None
    vault_transit_token: SecretStr | None = None
    vault_transit_mount: str = "transit"
    vault_transit_namespace: str | None = None
    vault_transit_timeout_seconds: float = Field(default=5.0, gt=0.0, le=60.0)
    vault_transit_ca_cert: str | None = None

    # --- Trust AI (Step 18 + Rooman AI Ollama) ---
    ai_allow_cloud_providers: bool = False
    ai_private_provider: Literal["ollama", "openai_compat"] = "ollama"
    ai_ollama_base_url: str | None = None
    ai_ollama_model: str = "llama3.2:3b"
    ai_ollama_num_ctx: int = Field(default=4096, ge=512, le=65536)
    ai_private_runtime_url: str | None = None
    ai_private_runtime_model: str = "private-default"
    ai_cloud_provider: Literal["none", "openai", "anthropic"] = "none"
    ai_cloud_api_key: SecretStr | None = None
    ai_cloud_model: str = "cloud-default"
    ai_cloud_zdr_approved: bool = False
    ai_default_monthly_jobs_limit: int = 500
    ai_default_monthly_tokens_limit: int = 2_000_000
    ai_provider_timeout_seconds: float = Field(default=30.0, gt=0.0, le=300.0)
    ai_worker_lease_ttl_seconds: int = Field(default=120, ge=10, le=3600)
    ai_job_max_retries: int = Field(default=2, ge=0, le=10)

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def allowed_host_list(self) -> list[str]:
        return [h.strip() for h in self.allowed_hosts.split(",") if h.strip()]

    @property
    def docs_enabled(self) -> bool:
        return self.env != "production"

    @model_validator(mode="after")
    def _guards(self) -> Settings:
        if self.ai_worker_lease_ttl_seconds <= self.ai_provider_timeout_seconds:
            raise ValueError("ai_worker_lease_ttl_seconds must exceed ai_provider_timeout_seconds")
        if "*" in self.cors_origin_list and self.env != "development":
            raise ValueError("wildcard CORS origin is only tolerated in development")
        if self.mailer_backend == "smtp" and not (self.smtp_host and self.smtp_host.strip()):
            raise ValueError("TRUST_SMTP_HOST is required when TRUST_MAILER_BACKEND=smtp")
        if self.env == "production":
            if self.malware_scanner != "clamav" or not self.clamav_host:
                raise ValueError(
                    "production requires TRUST_MALWARE_SCANNER=clamav and TRUST_CLAMAV_HOST"
                )
            if "*" in self.allowed_host_list:
                raise ValueError(
                    "production requires explicit TRUST_ALLOWED_HOSTS (wildcard '*' is forbidden)"
                )
            if self.vault_kms_provider != "hashicorp_transit":
                raise ValueError("production requires TRUST_VAULT_KMS_PROVIDER=hashicorp_transit")
            if not self.vault_kms_key_id:
                raise ValueError("production requires TRUST_VAULT_KMS_KEY_ID")
            if not self.vault_transit_addr:
                raise ValueError("production requires TRUST_VAULT_TRANSIT_ADDR")
            secrets = [
                self.database_url.get_secret_value(),
                self.migration_database_url.get_secret_value(),
                self.rabbitmq_url.get_secret_value(),
                self.s3_secret_key.get_secret_value(),
                self.hash_pepper.get_secret_value(),
                self.signature_webhook_secret.get_secret_value(),
            ]
            if any(_PLACEHOLDER_MARKER in s for s in secrets):
                raise ValueError("production refuses placeholder ('change-me') credentials")
            if any(o.startswith("http://") for o in self.cors_origin_list):
                raise ValueError("production requires https CORS origins")
            if not self.app_base_url.startswith("https://"):
                raise ValueError("production requires https TRUST_APP_BASE_URL")
            if self.jwt_private_key_pem is None:
                raise ValueError("production requires TRUST_JWT_PRIVATE_KEY_PEM")
            if not (self.require_email_verification and self.cookie_secure):
                raise ValueError("production requires email verification and secure cookies")
            if self.mailer_backend != "smtp":
                # "log" writes verification/reset links (tokens) into logs and delivers nothing;
                # "file" is a developer mailbox. Production requires real SMTP delivery.
                raise ValueError("production requires TRUST_MAILER_BACKEND=smtp (real delivery)")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
