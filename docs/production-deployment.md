# Production Deployment & Operations Guide

## 1. Production Architecture

Rooman Trust runs as a multi-container service behind a TLS-terminating reverse proxy or cloud load balancer:

- **`web`** (`nginxinc/nginx-unprivileged` on port `8080`): Serves the built React SPA (`apps/web/dist`), applies security headers (`CSP`, `HSTS`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`), and proxies `/api/` and `/health/` to `api:8000` over the internal Docker network.
- **`api`** (`uvicorn trust.api.app:create_app --factory`): Stateless FastAPI service running as non-root UID `10001`, enforcing PostgreSQL RLS (`trust_app`), RBAC, Vault envelope encryption, and audit logging.
- **`worker`** (`python -m trust.workers`): RabbitMQ consumer processing `trust.bootstrap`, `trust.contracts`, and `trust.forms` queues with healthcheck `--check`.
- **`migrate`**: One-shot Alembic runner (`alembic upgrade head`) using the `trust_owner` migration role before `api` or `worker` starts.
- **`postgres` / `rabbitmq` / `minio`**: Stateful backing services with persistent volumes (`pgdata`, `rabbitdata`, `miniodata`) and zero host-exposed ports in `infrastructure/docker/docker-compose.prod.yml`.

## 2. Required Production Environment Variables

In addition to `.env.example`, production (`TRUST_ENV=production`) strictly validates and refuses startup unless all of the following are configured:

| Variable | Requirement in Production |
| --- | --- |
| `TRUST_ENV` | `production` |
| `TRUST_DATABASE_URL` | Non-placeholder `trust_app` PostgreSQL DSN (RLS-enforced) |
| `TRUST_MIGRATION_DATABASE_URL` | Non-placeholder `trust_owner` PostgreSQL DSN |
| `TRUST_RABBITMQ_URL` | Non-placeholder AMQP URL |
| `TRUST_S3_SECRET_KEY` | Non-placeholder S3/MinIO secret key |
| `TRUST_CORS_ORIGINS` | Comma-separated `https://` origins (no `http://`, no `*`) |
| `TRUST_ALLOWED_HOSTS` | Explicit hostnames (e.g. `trust.example.com`) |
| `TRUST_APP_BASE_URL` | `https://` public web URL for email links |
| `TRUST_JWT_PRIVATE_KEY_PEM` | PEM-encoded EC P-256 private key from secret manager |
| `TRUST_VAULT_KMS_PROVIDER` | `hashicorp_transit` in production (`none` is blocked in production) |
| `TRUST_VAULT_KMS_KEY_ID` | Vault Transit key name (e.g. `rooman-trust-vault`; `EnvVaultKeyProvider` is forbidden) |
| `TRUST_VAULT_TRANSIT_ADDR` | `https://` Vault Transit base URL (HTTPS enforced in production) |
| `TRUST_VAULT_TRANSIT_TOKEN` | Vault Transit token from secret manager (`X-Vault-Token`, never logged) |
| `TRUST_VAULT_TRANSIT_MOUNT` | Optional Transit mount path (default `transit`) |
| `TRUST_VAULT_TRANSIT_NAMESPACE` | Optional Vault Enterprise namespace (`X-Vault-Namespace`) |
| `TRUST_VAULT_TRANSIT_TIMEOUT_SECONDS` | Optional HTTP request timeout in seconds (default `5.0`) |
| `TRUST_VAULT_TRANSIT_CA_CERT` | Optional path to custom PEM CA bundle for internal TLS |
| `TRUST_HASH_PEPPER` | Non-placeholder secret pepper |
| `TRUST_SIGNATURE_WEBHOOK_SECRET` | Non-placeholder webhook HMAC secret |
| `TRUST_REQUIRE_EMAIL_VERIFICATION` | `true` |
| `TRUST_COOKIE_SECURE` | `true` |
| `TRUST_MAILER_BACKEND` | `smtp` (or `log`; must not be `file`) |
| `TRUST_SMTP_HOST` | Required when `TRUST_MAILER_BACKEND=smtp` (plus `TRUST_SMTP_PORT`, `TRUST_SMTP_FROM_ADDRESS`, `TRUST_SMTP_USE_TLS`) |

## 3. Deployment Steps

1. Provision TLS termination in front of port `8080` and inject all production secrets from your secret manager.
2. Start the production stack using the production override:
   ```bash
   docker compose -f docker-compose.yml -f infrastructure/docker/docker-compose.prod.yml up -d --build
   ```
3. Verify `migrate` exited `0`, `api` and `worker` report `healthy`, and `/health/ready` returns HTTP `200`.

## 4. Database Migrations

- Migrations run automatically via the `migrate` service (`alembic -c /app/backend/alembic.ini upgrade head`).
- To check or run migrations manually:
  ```bash
  docker compose -f docker-compose.yml -f infrastructure/docker/docker-compose.prod.yml run --rm migrate
  ```
- Never run `scripts/seed_demo_data.py` in production (`TRUST_ENV=production` is hard-blocked).

## 5. Backup & Recovery

- **PostgreSQL (`pgdata`):**
  - Backup (`Makefile` target): `make backup` runs `pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB"` into `backups/`.
  - Restore: `make restore FILE=backups/<dump>.dump` runs `pg_restore --clean --if-exists`.
  - Schedule automated encrypted off-host `pg_dump` (or managed PostgreSQL PITR) before every release.
- **Object Storage (`miniodata` / S3 buckets `trust-quarantine` and `trust-released`):**
  - Mirror or enable bucket versioning + cross-region replication (`mc mirror` or cloud S3 replication) for both buckets alongside database backups.

## 6. Monitoring & Troubleshooting

- **Probes:** `/health/live` (process liveness) and `/health/ready` (PostgreSQL connectivity, returns `503` when DB is unreachable).
- **Metrics:** `GET /metrics` (internal-only Prometheus text exposition) and `infrastructure/monitoring/prometheus.yml` (`rooman-trust-api` + `rabbitmq` scrape jobs) provide cloud-agnostic observability; wire Alertmanager for RabbitMQ dead-letter queue depth and `trust_http_requests_5xx_total` alerts.
- **Edge Rate Limiting:** `infrastructure/docker/nginx.prod.conf` enforces `limit_req` (`15r/m`, burst `10` on `/api/v1/auth/`, and `120r/m`, burst `40` on `/api/`).
- **Structured logs:** All API and worker logs emit JSON with automatic `[REDACTED]` scrubbing for secrets, tokens, and credentials.

## 7. Vault KMS Key Rotation & Known Limitations

- **Vault Transit Key Rotation:**
  1. Trigger key rotation in HashiCorp Vault (`vault write -f transit/keys/<TRUST_VAULT_KMS_KEY_ID>/rotate`) or via `HashiCorpTransitKmsClient.rotate_key()`.
  2. Vault increments the key version (`v1` -> `v2`). New Vault items wrap their per-item DEKs with `vault:v2:...`.
  3. Existing Vault items retain their `vault:v1:...` wrapped DEK and continue decrypting without downtime; optionally re-wrap old DEKs with `transit/rewrap/<key>` during maintenance windows before retiring `min_decryption_version`.
- **Live Vault Transit Integration-Test Procedure (disposable local container):**
  1. Start a disposable dev Vault container (`docker run -d --rm --name trust-vault-transit-test -p 127.0.0.1:8200:8200 -e VAULT_DEV_ROOT_TOKEN_ID=disposable-dev-token hashicorp/vault:latest`).
  2. Enable Transit and create the test key (`vault secrets enable transit` and `vault write -f transit/keys/rooman-trust-vault`).
  3. Point `HashiCorpTransitKmsClient` at `http://127.0.0.1:8200` (`env="development"`) and verify `encrypt_secret` (`v1`), `decrypt_secret`, `rotate_key` (`v2`), backward decryption of `v1`, cross-tenant rejection (`VaultCryptoError`), invalid token rejection (`VaultKeyProviderUnavailable`), and unreachable KMS rejection (`VaultKeyProviderUnavailable`).
  4. Remove the disposable container (`docker rm -f trust-vault-transit-test`). Never run dev-mode Vault or dev tokens in production.

### Known Limitations Before Public Launch

1. **Deployment-Time Credentials & KMS Endpoint:** Configure live `TRUST_VAULT_TRANSIT_ADDR`, `TRUST_VAULT_TRANSIT_TOKEN`, `TRUST_VAULT_KMS_KEY_ID`, and SMTP credentials in the target deployment secret manager.
2. **TLS Termination:** Place a TLS-terminating reverse proxy/load balancer in front of `web:8080`.
