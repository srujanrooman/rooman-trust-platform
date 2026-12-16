# Rooman Trust — Production Deployment Guide (`trust.rooman.com`)

**Target Domain:** `https://trust.rooman.com`  
**Status Summary:** Compose overrides, non-root Dockerfiles, Nginx TLS proxy config, and monitoring configs are **Completed and tested** (syntax/config verified); live deployment to `trust.rooman.com` is **Blocked by Rooman IT** (DNS, TLS cert, Vault, SMTP, Ollama, and production secrets).

---

## 1. Security & Container Guarantees (`docker-compose.prod.yml`)

- **Non-root execution:** Backend (`api`, `worker`, `migrate`, `minio-init`) runs as `USER 10001` (`trust`); `web` runs as `nginx-unprivileged` (`101`).
- **No silent dev/mock fallbacks:** `TRUST_ENV=production`, `TRUST_MAILER_BACKEND=smtp`, `TRUST_VAULT_KMS_PROVIDER=hashicorp_transit`, `TRUST_SIGNATURE_PROVIDER=rooman_sign`, `TRUST_REQUIRE_EMAIL_VERIFICATION=true`, `TRUST_COOKIE_SECURE=true`, and `Settings._guards()` rejects `change-me` credentials, `http://` CORS/base URLs, wildcard CORS, or `file` mailer.
- **Redis Rate Limiting:** Enabled via `TRUST_REDIS_URL=redis://:${REDIS_PASSWORD}@redis:6379/0` with `--requirepass ${REDIS_PASSWORD}` in `docker-compose.prod.yml`.
- **Private Networking & Ports:** `postgres`, `rabbitmq`, `minio`, `redis`, `api`, and `worker` bind **zero** host ports; `web` binds strictly to `127.0.0.1:8080`.

---

## 2. Deployment Steps (On Rooman Production Host)

1. Populate `/etc/rooman-trust/prod.env` (`chmod 600`, `chown root:root`) from `infrastructure/docker/production.env.example`.
2. Install `infrastructure/docker/nginx.trust.rooman.com.conf` to `/etc/nginx/sites-available/trust.rooman.com`, provision TLS cert, and reload host Nginx.
3. Start the application stack:
   ```bash
   docker compose --profile cache \
     -f docker-compose.yml \
     -f infrastructure/docker/docker-compose.prod.yml \
     --env-file /etc/rooman-trust/prod.env \
     up -d --build
   ```
4. Start the internal monitoring stack (`127.0.0.1` loopback only):
   ```bash
   docker compose \
     -f docker-compose.yml \
     -f infrastructure/monitoring/docker-compose.monitoring.yml \
     --env-file /etc/rooman-trust/prod.env \
     up -d
   ```
5. Verify `https://trust.rooman.com/health/ready` returns `200` and `/docs` + `/metrics` return `404`.
6. Schedule `scripts/backup_postgres.sh` and `scripts/minio_backup.py` with off-host replication.
