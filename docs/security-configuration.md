# Security and Configuration Foundation

- **Secrets:** only `.env.example` (placeholders) is tracked. `.env`, keys and dumps are gitignored. CI runs `scripts/check_no_secrets.py` and gitleaks; pre-commit runs both.
- **Conventions:** configuration via `TRUST_*` environment variables (pydantic-settings). Secrets are `SecretStr` and never logged. Production values come from a secret manager (not chosen yet; RT-023); production mode **refuses** `change-me` credentials, wildcard or non-HTTPS CORS origins, and disables `/docs`.
- **CORS:** explicit origin allow-list, no credentials, explicit methods/headers.
- **Request validation:** Pydantic models; body size capped (`TRUST_MAX_REQUEST_BYTES`); problem+json errors.
- **Headers:** nosniff, frame deny, no-referrer, permissions policy, `Cache-Control: no-store`, CSP `default-src 'none'` on API (relaxed only for docs), HSTS in production.
- **Authentication integration point:** `trust.platform.identity.get_principal` fails closed (401) until Step 13. There is no development bypass.
- **Logging redaction:** keys matching password/secret/token/authorization/api key/cookie/credential/bank/tax id are replaced with `[REDACTED]`; Bearer tokens and credentials in URLs are scrubbed from messages and exceptions.
- **Dependency scanning:** `pip-audit`, `npm audit`, Dependabot, image scanning in CI (container scan tooling to be added with the first image pipeline).
- **Data:** local development uses synthetic data only.
