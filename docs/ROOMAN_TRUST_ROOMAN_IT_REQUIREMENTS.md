# Rooman Trust — Rooman IT Infrastructure Requirements

All items below are **Blocked by Rooman IT** (or **Requires a second server or external backup destination**) before the first production cutover to `https://trust.rooman.com`.

---

## 1. Blocked by Rooman IT

- **Domain & TLS (`trust.rooman.com`):** DNS `A`/`AAAA` record pointing to reverse proxy + TLS certificate (`/etc/letsencrypt/live/trust.rooman.com/{fullchain,privkey}.pem`) + firewall allowing `80/443` only.
- **HashiCorp Vault (Raft + Transit):** Private-network Vault (`https://vault.internal.rooman:8200`) initialized & unsealed, `transit` engine enabled with key `rooman-trust-kek`, CA cert (`/etc/rooman-trust/certs/vault-ca.crt`), and scoped Transit token.
- **Rooman Internal SMTP:** Relay host (`smtp.internal.rooman:587`), TLS/credentials (`TRUST_SMTP_USERNAME`, `TRUST_SMTP_PASSWORD`), authorized senders (`no-reply@trust.rooman.com`, `alerts@trust.rooman.com`), and ops recipient (`ROOMAN_ALERT_TO`).
- **Ollama Local AI:** Private-network Ollama (`http://ollama.internal.rooman:11434`) with pulled model (`llama3.2:3b`).
- **Production Secrets (`/etc/rooman-trust/prod.env`, `chmod 600`):** Unique high-entropy passwords/keys for `POSTGRES_PASSWORD`, `TRUST_APP_PASSWORD`, `RABBITMQ_DEFAULT_PASS`, `REDIS_PASSWORD`, `MINIO_ROOT_*`, dedicated least-privilege `TRUST_S3_ACCESS_KEY`/`TRUST_S3_SECRET_KEY`, `TRUST_BACKUP_S3_*` (using `infrastructure/storage/minio-backup-policy.json`), `TRUST_JWT_PRIVATE_KEY_PEM`, `TRUST_HASH_PEPPER`, `TRUST_SIGNATURE_WEBHOOK_SECRET`, and `GRAFANA_ADMIN_PASSWORD`.

---

## 2. Requires a Second Server or External Backup Destination

- **Off-Host Backup Storage:** Dedicated secondary server, NAS mount, or external MinIO target to receive encrypted PostgreSQL dumps (`scripts/backup_postgres.sh`) and MinIO incremental archives (`scripts/minio_backup.py`), plus `/etc/rooman-trust/backup.pass` (`chmod 600`).
