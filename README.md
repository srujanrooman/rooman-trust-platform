# Rooman Trust — Platform Repository

AI-native, multi-tenant SaaS for SME business trust (contracts, forms, vault, privacy/compliance, task-specific AI).
This repository is the **implementation** of the Spec-Driven Development (SDD) package `Rooman_Trust_Development_Pack`
(architecture Steps 1–11). **The SDD documents are the source of truth; code follows them.**

> **Status: Release Candidate (`v1.0.0-rc1`).** Core platform and business modules (`identity`, `tenancy`, `authorization`, `audit`, `administration`, `vendors`, `contracts`, `forms`, `vault`, `documents`, `trust_ai`, `privacy_compliance`) are implemented with PostgreSQL RLS, Alembic migrations (`0001`–`0008`), RabbitMQ workers, MinIO object storage, Rooman-branded React UI, HashiCorp Vault Transit KMS adapter, SMTP mailer, and Prometheus `/metrics`. `platform/integrations` and `modules/workflow` remain placeholder packages, and frontend `/audit` and `/settings` routes render placeholders. Production deployment still requires live KMS/SMTP credentials, public TLS termination, and Alertmanager configuration (see [docs/production-deployment.md](docs/production-deployment.md)).

## Quick start

Prerequisites: Python 3.12+, Node 24, Docker Desktop (Compose v2), Git.

```bash
cp .env.example .env                       # local-only placeholder credentials
python -m venv .venv && .venv/Scripts/python -m pip install -e "backend[dev]"   # Windows (use .venv/bin on Linux/macOS)
(cd apps/web && npm ci)
docker compose up -d postgres rabbitmq minio minio-init   # infrastructure
(cd backend && ../.venv/Scripts/python -m alembic upgrade head)
(cd backend && ../.venv/Scripts/python -m uvicorn trust.api.app:create_app --factory --reload)   # API on :8000
(cd apps/web && npm run dev)               # web on :5173
```

Or run everything in containers: `docker compose up -d --build` (api :8000, web :5173, RabbitMQ UI :15672, MinIO console :9001).

Details: [docs/local-development.md](docs/local-development.md) · [docs/troubleshooting.md](docs/troubleshooting.md)

## Layout

```text
apps/api, apps/workers   entrypoints (composition roots)
apps/web                 React + TypeScript + Vite frontend
backend/src/trust/
  platform/              identity, tenancy, authorization, audit, integrations, administration
  modules/               vendors, contracts, forms, vault, workflow, documents, trust_ai, privacy_compliance
  shared/                settings, logging, db (tenant sessions), outbox, storage
  api/, workers/         HTTP and async composition
backend/migrations       Alembic (owner role)
infrastructure/          docker, database, messaging, storage, monitoring
tests/                   unit, integration, security, performance (e2e in apps/web/e2e)
docs/                    developer documentation
```

Why this differs from the first proposal and from Step 10: see [docs/architecture-overview.md](docs/architecture-overview.md).

## Common commands
`make up | down | migrate | lint | typecheck | test | secrets | backup | restore` (see [Makefile](Makefile)).

## Contributing
[CONTRIBUTING.md](CONTRIBUTING.md) · [docs/git-workflow.md](docs/git-workflow.md) · Security: never commit `.env` or real data.
