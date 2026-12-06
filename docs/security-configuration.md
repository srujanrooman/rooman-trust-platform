# Security and Configuration Foundation

- **Secrets:** only `.env.example` (placeholders) is tracked. `.env`, keys and dumps are gitignored. CI runs `scripts/check_no_secrets.py` and gitleaks; pre-commit runs both.
- **Conventions:** configuration via `TRUST_*` environment variables (pydantic-settings). Secrets are `SecretStr` and never logged. Production values come from a secret manager; production mode **refuses** `change-me` credentials, wildcard or non-HTTPS CORS origins, non-HTTPS `TRUST_APP_BASE_URL`, missing `TRUST_JWT_PRIVATE_KEY_PEM`, missing `TRUST_VAULT_KMS_KEY_ID`, `TRUST_MAILER_BACKEND=file`, disabled email verification or insecure cookies, and disables `/docs` and `/openapi.json`.
- **Trusted Hosts & CORS:** `TRUST_ALLOWED_HOSTS` enables `TrustedHostMiddleware` when set to an explicit host allow-list; CORS uses an explicit origin allow-list, credentials enabled for `SameSite=Strict` refresh cookies, and explicit methods/headers.
- **Request validation:** Pydantic models; body size capped (`TRUST_MAX_REQUEST_BYTES`); problem+json errors.
- **Headers:** nosniff, frame deny, no-referrer, permissions policy, `Cache-Control: no-store`, CSP `default-src 'none'` on API (relaxed only for docs), HSTS in production.
- **Authentication integration point:** `trust.platform.identity.get_principal` fails closed (401) until Step 13. There is no development bypass.
- **Logging redaction:** keys matching password/secret/token/authorization/api key/cookie/credential/bank/tax id are replaced with `[REDACTED]`; Bearer tokens and credentials in URLs are scrubbed from messages and exceptions.
- **Dependency scanning:** `pip-audit`, `npm audit`, Dependabot, image scanning in CI (container scan tooling to be added with the first image pipeline).
- **Data:** local development uses synthetic data only.
- **Vault Envelope Encryption & KMS:**
  - Development/test environments may use `EnvVaultKeyProvider` (`TRUST_VAULT_MASTER_KEY`). Production (`TRUST_ENV=production`) forbids `EnvVaultKeyProvider` and requires `TRUST_VAULT_KMS_PROVIDER=hashicorp_transit` with `TRUST_VAULT_KMS_KEY_ID`, `TRUST_VAULT_TRANSIT_ADDR` (HTTPS required in production), and `TRUST_VAULT_TRANSIT_TOKEN` (injected via secret manager, never logged).
  - Optional settings: `TRUST_VAULT_TRANSIT_MOUNT` (default `transit`), `TRUST_VAULT_TRANSIT_NAMESPACE`, `TRUST_VAULT_TRANSIT_TIMEOUT_SECONDS` (default `5.0`), and `TRUST_VAULT_TRANSIT_CA_CERT`. TLS verification is always enabled.
  - **Key Rotation:** Vault Transit ciphertexts (`vault:v{N}:...`) embed the key version in the wrapped DEK metadata stored alongside each Vault item (`key_ref=kms:<key_id>`). Rotating the Transit key in Vault (`POST /v1/{mount}/keys/{key_id}/rotate` or `HashiCorpTransitKmsClient.rotate_key`) causes new DEK wraps to use `vault:v{N+1}:...`, while existing items continue unwrapping seamlessly via their stored ciphertext version until re-wrapped.
