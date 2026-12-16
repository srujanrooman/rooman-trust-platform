# Rooman Trust — Security Hardening Audit

---

## 1. Security Controls Matrix

| Domain | Status | Implementation & Verification |
|---|---|---|
| **Authentication & Passwords** | **Complete** | Argon2id password hashing (`argon2-cffi`), EC P-256 (`ES256`) short-lived access tokens (`900s`) in memory only, httpOnly `SameSite=Strict` refresh cookie, account lockout (`5` failures / `900s`), TOTP & WebAuthn MFA |
| **Refresh-Token Rotation & Replay** | **Complete** | `AuthSession.previous_refresh_hash` detects replay and revokes session (`refresh_reuse_detected`), with a 3-second concurrent/reload grace window (`auth.refresh_grace_reissue`) |
| **Authorization & 4-Eyes** | **Complete** | RBAC catalogue (`catalogue.py`), `HUMAN_ONLY` guard (`contract.approve`, `vault.item.reveal`, etc.), `vault.item.reveal` excluded from `tenant_admin` (requires `vault_revealer` + 4-eyes + step-up) |
| **Tenant Isolation & PostgreSQL RLS** | **Complete** | Non-owner `trust_app` DB role, transaction-local `set_config('app.tenant_id', ..., true)`, **97** RLS-enforced tables verified, cross-tenant API/UI isolation verified (`404`/`0` rows) |
| **Encryption & Vault Transit** | **Complete (code)** / **Blocked by Rooman infrastructure (live Vault)** | AES-256-GCM envelope encryption (`vault/crypto.py`); `HashiCorpTransitKmsClient` enforces HTTPS in production (`vault.hcl` Raft + TLS) |
| **File Upload & Malware Scanning** | **Complete** | 10 MB upload cap (`max_upload_bytes`), quarantine-then-released MinIO buckets, `SignatureScanner` magic-byte/PDF structure check (verified rejecting malformed 5 MB upload with `422` in `149.41 ms`) |
| **Rate Limiting** | **Implemented and code-reviewed** / **Automated tests passed** (live `--requirepass` Redis **Configured but not live-tested**) | Nginx `limit_req` (`15r/m` auth, `120r/m` API) in `nginx.prod.conf`; single-path `trust.shared.rate_limiter` wired in `app.py` (unauthenticated abuse paths) & `auth.py` (`get_principal` using verified `Principal.tenant_id`/`user_id`, ignoring `X-Tenant-Id`), HTTP `429` + `Retry-After`, fail-open outage behavior, `REDIS_PASSWORD` in `docker-compose.prod.yml`. Remaining risks: fail-open permits traffic during Redis outage; IP extraction requires `--proxy-headers --forwarded-allow-ips` behind Nginx |
| **Security Headers, CORS & Trusted Hosts** | **Complete** | `TrustedHostMiddleware`, strict `https://` CORS in production, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, `Strict-Transport-Security`, CSP, `/docs` disabled in prod |
| **SSRF & Webhook Security** | **Complete** | DNS/IP pinning, private IP blocking, redirect blocking, HMAC verification (`X-Rooman-Payment-Signature`, `signature_webhook_secret`) |
| **Audit Logging** | **Complete** | Immutable tenant `AuditEvent` & `PlatformAuditEvent`, `_FORBIDDEN_KEYS` secret scrubbing, `/audit` UI + `GET /api/v1/audit-events` |
| **Dependency & Secret Scanning** | **Complete** | `pip-audit`: `0` vulnerabilities; `npm audit --omit=dev --audit-level=high`: `0` vulnerabilities; `scripts/check_no_secrets.py`: `secret check: ok` |

---

## 2. Hardening Fixes Applied

1. **`docker-compose.prod.yml`:** Switched mailer from `log` to `smtp`, replaced MinIO root credentials in app env with dedicated `TRUST_S3_ACCESS_KEY`/`TRUST_S3_SECRET_KEY`, added Vault Transit/Ollama/Redis env vars, bound `web` to `127.0.0.1:8080`, and enabled `--workers 4 --proxy-headers`.
2. **`nginx.prod.conf` & `nginx.trust.rooman.com.conf`:** Blocked `/metrics` publicly (`404`), enforced TLS 1.2/1.3 and `X-Forwarded-Proto: https`, and added WebSocket upgrade headers with `300s` timeouts.
3. **Production Guards Note:** `Settings._guards()` in `settings.py` still permits default `allowed_hosts="*"` and `vault_kms_provider="none"` when `env="production"` (used by unit tests in `test_api_app.py`). Production deployments **must** use `production.env.example` (`TRUST_ALLOWED_HOSTS=trust.rooman.com`, `TRUST_VAULT_KMS_PROVIDER=hashicorp_transit`, `TRUST_MAILER_BACKEND=smtp`).
