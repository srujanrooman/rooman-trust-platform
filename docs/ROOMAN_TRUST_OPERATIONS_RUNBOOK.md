# Rooman Trust — Operations Runbook

---

## 1. Health Checks & Monitoring Endpoints

| Component | Endpoint / Command | Status |
|---|---|---|
| **API Liveness / Readiness** | `GET /health/live`, `GET /health/ready` | **Completed and tested** (`200` DB check) |
| **API Metrics (internal)** | `GET http://api:8000/metrics` (blocked externally by Nginx) | **Completed and tested** |
| **Worker Metrics (internal)** | `GET http://worker:9100/metrics` (`trust.workers.metrics`) | **Completed and tested** (verified live in `worker` container) |
| **Worker AMQP Roundtrip** | `python -m trust.workers --check` | **Completed and tested** |
| **Prometheus + Rules (`13` rules)** | `promtool check config` & `promtool check rules` | **Completed and tested** |
| **Alertmanager Config** | `render_alertmanager.py` + `amtool check-config` | **Completed and tested** (live SMTP alert delivery **Blocked by Rooman IT**) |
| **PostgreSQL / RabbitMQ / Redis** | `pg_isready`, `rabbitmq-diagnostics ping`, `redis-cli ping` | **Completed and tested** (Redis auth **Configured but not live-tested**) |

---

## 2. Worker Metrics & Alerts

Worker exposes Prometheus metrics on internal `:9100/metrics` (never exposed on host ports):
- Availability & broker: `trust_worker_up`, `trust_worker_rabbitmq_up`
- Queue depth (main + `.dlq`): `trust_worker_queue_depth{queue=...}`
- Outbox backlog & stuck jobs (>5m unpublished): `trust_worker_outbox_pending`, `trust_worker_outbox_stuck`
- Throughput & errors: `trust_worker_jobs_completed_total`, `trust_worker_jobs_failed_total`, `trust_worker_jobs_retried_total`, `trust_worker_job_duration_seconds_sum`, `trust_worker_job_duration_seconds_count`

Alert rules in `infrastructure/monitoring/alerts.yml`:
- `RoomanTrustWorkerDown`, `RoomanTrustWorkerQueueBacklog` (>100), `RoomanTrustWorkerStuckJobs` (>0), `RoomanTrustWorkerDlqMessages` (>0), plus API, Postgres, RabbitMQ, MinIO, Vault, Ollama, Disk (>85%), Memory (>90%).

---

## 3. Baseline Performance & Restart Recovery (Measured)

- **Login:** `200 OK` in `459.22 ms`
- **Concurrent `/health/ready` (20 concurrent):** `20/20` OK (`p50=1670.35 ms`, `p95=1696.94 ms`, single dev worker)
- **Concurrent API reads (30 reqs, 15 workers):** `30/30` OK (`19.0 rps`, `p50=640.36 ms`, `p95=1073.81 ms`)
- **Malformed 5 MB PDF Upload:** `422` in `149.41 ms` (`SignatureScanner`)
- **API + Worker Restart Recovery:** `9.29 s` to `/health/ready == 200`

---

## 4. Standard Procedures

- **Restart:** `docker compose -f docker-compose.yml -f infrastructure/docker/docker-compose.prod.yml --env-file /etc/rooman-trust/prod.env restart api worker`
- **Log Rotation:** `json-file` capped at `50m` x `10` per container in `docker-compose.prod.yml`.
- **Secret Rotation:** Update `/etc/rooman-trust/prod.env`, recreate `api` + `worker` (`up -d --no-deps api worker`). Rotate Vault Transit key with `vault write -f transit/keys/rooman-trust-kek/rotate`.
