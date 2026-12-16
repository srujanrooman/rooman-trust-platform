# Rooman Trust — Production Readiness Audit (Reconciled & Evidence-Backed)

**Target Domain:** `https://trust.rooman.com`  
**Repository:** `srujanrooman/rooman-trust-platform` (`main`, Alembic head `0021`)  
**Philosophy:** Rooman-owned infrastructure and shared services (PostgreSQL, RabbitMQ, Redis, MinIO, HashiCorp Vault Raft+Transit, Rooman SMTP, Ollama local AI, Prometheus, Alertmanager, Grafana).

---

## 1. Executive Verdict

**Verdict:** **NOT YET READY FOR PRODUCTION CUTOVER**

All repository-controlled implementations (MinIO encrypted incremental backup/restore, PostgreSQL encrypted backup/restore, single-path Redis rate limiting, worker `:9100/metrics`, Prometheus/Alertmanager rules, and production Compose/Nginx configs) are **Implemented and code-reviewed** with **Automated tests passed** (`183/183` backend unit, `65/65` frontend Vitest). However:
1. Integration suite execution in the current post-restart host session could not reach Docker (`1 passed, 193 skipped` in `tests/integration/`).
2. Live Prometheus/Alertmanager scraping, worker crash (`SIGKILL`) & RabbitMQ outage alert firing, and live `--requirepass` Redis enforcement are **Configured but not live-tested**.
3. Live Rooman infrastructure (DNS/TLS for `trust.rooman.com`, Vault Raft+Transit, Rooman SMTP, Ollama, production secrets, off-host backup destination) remains **Blocked by Rooman IT**.

---

## 2. Discrepancy Reconciliation Table

| Area | Prior / Conflicting Claim | Actual Repository & Test Evidence | Corrected Status |
|---|---|---|---|
| **MinIO Backup (`scripts/minio_backup.py`, `infrastructure/storage/minio-backup-policy.json`)** | Security review claimed MinIO backup script/policy did not exist or lacked evidence | Both files exist in working tree (`10,169` B and `460` B): AES-256-GCM (`PBKDF2HMAC` 200k), incremental `ETag`+`Size` cache, `manifest.json` SHA-256 + `ContentType`/`Metadata`, 30-day pruning, isolated `dr-verify-*` restore, read-only IAM policy. Automated test `test_minio_encrypted_incremental_backup_and_isolated_restore` passed; prior live run (`task-11971.log`, `2026-12-14`) backed up `231` objects, reused `231` incrementally, and restored `231/231` SHA-256 verified | **Implemented and code-reviewed** / **Automated tests passed** / **Live runtime test passed** (off-host target **Blocked by Rooman IT**) |
| **Backend Unit Count (`173` vs `183`)** | Earlier baseline reported `173` unit tests vs `183` later | Baseline pre-A-01 had `169` unit tests; initial `test_workflow_and_fixes.py` had `4` tests (`173`), later expanded to `10` tests (`179`), plus `4` tests in `tests/unit/test_prod_infra_gaps.py` = **`183` total**. Current run `.venv/Scripts/python.exe -m pytest tests/unit/ -q`: **`183 passed in 10.88s`** | **Automated tests passed** (`183/183`) |
| **Backend Integration Suite** | Previous reports cited `167–174` integration passes | Current run `.venv/Scripts/python.exe -m pytest tests/integration/ -q`: **`1 passed, 193 skipped`** because Docker Desktop (`//./pipe/dockerDesktopLinuxEngine`) was not running after host restart | **Blocked by local Docker daemon** in current session (historical runs passed when Docker was up) |
| **Frontend Unit Suite** | Reported `65/65` passed | Current isolated run `npx vitest run --no-file-parallelism`: **`16 files / 65 passed`** (`0` failed). Note: an earlier contended run timed out in `contracts/pages.test.tsx:152` while pytest ran concurrently, then passed standalone (`6/6`) and in clean full run (`65/65`) | **Automated tests passed** (`65/65`) |
| **Redis Rate Limiting (`rate_limiter.py`, `app.py`, `auth.py`, `identity/router.py`)** | Broken duplicate `auth_rate_limit_dependency` was found in `identity/router.py` with `SyntaxError` on line 99 and `tid = getattr(ctx.settings, "tenant_id", "")` always empty | Removed broken duplicate block from `identity/router.py`; single implementation in `app.py` (abuse paths `/api/v1/auth/login`, `/register`, `/oidc/exchange`, `/password-reset*`, `/refresh`, `/f/`) and `auth.py` (`get_principal` using verified `Principal.tenant_id`/`user_id`, ignoring `X-Tenant-Id`), HTTP `429` + `Retry-After`, fail-open outage behavior. Automated tests `test_rate_limiter_concurrency_and_fail_open`, `test_app_enforces_429_and_retry_after_on_auth_and_authenticated_routes` passed | **Implemented and code-reviewed** / **Automated tests passed** / Multi-worker live `--requirepass` Redis **Configured but not live-tested** |
| **Worker Monitoring (`metrics.py`, `runner.py`, `alerts.yml`)** | Reported as complete end-to-end | `WorkerMetrics` (`0.0.0.0:9100/metrics`, internal network only) + `collect_queue_metrics` + 4 alert rules (`RoomanTrustWorkerDown`, `RoomanTrustWorkerQueueBacklog`, `RoomanTrustWorkerStuckJobs`, `RoomanTrustWorkerDlqMessages`) exist and passed `test_worker_metrics_http_server`, `promtool check config/rules` (`13` rules), and `2026-12-14` live `worker` container `:9100/metrics` + `9.29 s` restart check. **Gap:** live Prometheus scraping, worker `SIGKILL` crash alert firing, and RabbitMQ outage alert firing were **not** executed live | **Implemented and code-reviewed** / **Automated tests passed** / Crash & RabbitMQ outage alert firing **Configured but not live-tested** |

---

## 3. Evidence-Backed Status Matrix

| Category | Status | Evidence (Files, Commands, Results) |
|---|---|---|
| **Backend Unit Suite** | **Automated tests passed** | `.venv/Scripts/python.exe -m pytest tests/unit/ -q` -> `183 passed in 10.88s` |
| **Frontend Unit Suite** | **Automated tests passed** | `npx vitest run --no-file-parallelism` -> `16 files / 65 passed` |
| **Backend Integration Suite** | **Configured / Skipped (Docker down)** | `.venv/Scripts/python.exe -m pytest tests/integration/ -q` -> `1 passed, 193 skipped` (`dockerDesktopLinuxEngine` unavailable) |
| **PostgreSQL Encrypted Backup & Restore** | **Live runtime test passed** | `scripts/backup_postgres.sh`; `2026-12-14` isolated restore into `trust_dr_verify` (`111` tables, `97` RLS tables, `156` tenants) |
| **MinIO Encrypted Incremental Backup & Restore** | **Automated tests passed** + **Live runtime test passed** | `scripts/minio_backup.py`, `infrastructure/storage/minio-backup-policy.json`; `test_minio_encrypted_incremental_backup_and_isolated_restore`; `task-11971.log` (`231/231` SHA-256 verified) |
| **Redis Rate Limiter** | **Implemented and code-reviewed** + **Automated tests passed** | `backend/src/trust/shared/rate_limiter.py`, `app.py`, `auth.py`; `test_rate_limiter_concurrency_and_fail_open`, `test_app_enforces_429_and_retry_after_on_auth_and_authenticated_routes` |
| **Worker Metrics & Alerts** | **Implemented and code-reviewed** + **Automated tests passed** + **Live endpoint checked** | `backend/src/trust/workers/metrics.py`, `runner.py`, `infrastructure/monitoring/alerts.yml`; `test_worker_metrics_http_server`; `promtool check rules` (`13` rules); `2026-12-14` live `:9100/metrics` check |
| **Alertmanager & Prod Compose Configs** | **Implemented and code-reviewed** + **Config validated** | `amtool check-config` (`SUCCESS`); `docker compose ... config --quiet` (`prod_compose=0`, `monitoring_compose=0`) |
| **Vault Transit, Rooman SMTP, Ollama, `trust.rooman.com` DNS/TLS, Off-Host Backup** | **Blocked by Rooman IT** | Requires live Rooman infrastructure, credentials, and secondary backup target |
