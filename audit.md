# Rooman Trust Platform — Audit & Remediation Roadmap

**Repository:** rooman-trust-platform
**Status:** Release Candidate v1.0.0-rc1
**Audit Date:** 2026-12-14
**Purpose:** Track identified gaps and work through them step by step.

---

## How to use this file

Each section below lists findings with a priority, severity, and a checkbox. As you complete items, check them off (`- [x]`) and update the status. PRs should reference the item ID.

---

## 1. Critical Gaps (must fix before production)

| ID | Area | Finding | Severity | Suggested fix | Status |
|----|------|---------|----------|---------------|--------|
| A-01 | Backend | `modules/workflow/` is an empty placeholder (`__init__.py` only). No BPMN/approval workflow engine exists. | High | Implement workflow module: task definitions, state machine, transitions, assignees, deadlines, audit trail. | - [ ] |
| A-02 | Frontend | Routes `/audit` and `/settings` render `ModulePlaceholder` — no actual UI. | Medium | Build AuditPage (audit events viewer, exports) and SettingsPage (tenant settings, preferences, billing). | - [ ] |
| A-03 | Backend | `docs/openapi/openapi.json` does not exist. Frontend `generate:api` script references it and will fail. | High | Generate OpenAPI spec from FastAPI app, or hand-author `docs/openapi/openapi.json`. | - [ ] |
| A-04 | Config | `.env` is incomplete — missing ~20 production-relevant env vars vs `.env.example` (JWT, SMTP, Vault KMS, OIDC, vendor/contract secrets). | High | Complete `.env` with all placeholder values from `.env.example`. Never commit real secrets. | - [ ] |
| A-05 | Backend | No application-level per-tenant API rate limiting / throttling. Nginx has rate limits but app has none. | Medium | Add Redis-backed rate limiter middleware keyed by tenant + API key. | - [ ] |

---

## 2. Missing Core Features

| ID | Area | Finding | Severity | Suggested fix | Status |
|----|------|---------|----------|---------------|--------|
| B-01 | Backend | No billing / subscription management module. No Stripe/PayPal integration, plan tiers, invoicing, usage-based billing. | High | Add `modules/billing/`: plans, subscriptions, invoices, payment providers, usage metering. | - [ ] |
| B-02 | Backend | Only OIDC federation supported. No SAML 2.0 for enterprise customers. | Medium | Add SAML 2.0 SP support to `platform/identity/` (metadata, ACS, SLO). | - [ ] |
| B-03 | Backend | No general notification center. WebSocket exists only for contract collaboration. | Medium | Add `modules/notifications/`: in-app alerts, email push preferences, notification templates, digest. | - [ ] |
| B-04 | Backend | No multi-region / data residency controls. Single MinIO + Postgres assumption. | Medium | Add region selection at tenancy level; route storage/db per tenant region. | - [ ] |
| B-05 | Backend | No automated compliance reporting (SOC2 / ISO 27001). Manual evidence collection only. | Medium | Add compliance report generation: control evidence packs, auditor-ready PDF/JSON exports. | - [ ] |
| B-06 | Backend | No anomaly detection / UEBA. Basic security alerts only. | Low | Add `platform/security_audit/anomaly.py`: baseline behavior, anomaly scoring, alerts. | - [ ] |
| B-07 | Backend | No full DMS version history outside contracts. Documents module is extraction/FTS only. | Low | Add document versioning: check-in/check-out, version history, restore previous. | - [ ] |
| B-08 | Backend | No calendar / scheduling module as standalone. | Low | Add `modules/calendar/`: events, reminders, deadlines, integration with contracts/forms. | - [ ] |
| B-09 | Backend | AI gateway does inference routing only. No fine-tuning or custom model training pipeline. | Low | Add `modules/trust_ai/training.py`: fine-tune jobs, model registry, evaluation. | - [ ] |

---

## 3. Production Readiness

| ID | Area | Finding | Severity | Suggested fix | Status |
|----|------|---------|----------|---------------|--------|
| C-01 | Deploy | Live KMS/SMTP credentials required; currently dev placeholders in `.env`. | High | Provision HashiCorp Vault Transit + SMTP relay; update `.env` with production values. | - [ ] |
| C-02 | Deploy | Public TLS termination not configured. | High | Configure nginx prod TLS (cert-manager / Let's Encrypt), HSTS, secure headers. | - [ ] |
| C-03 | Deploy | Alertmanager not configured for production. | Medium | Render `infrastructure/monitoring/alertmanager.yml.tmpl` with real SMTP + routes. | - [ ] |
| C-04 | Security | No secret scanning in CI beyond local `scripts/check_no_secrets.py`. | Medium | Add `pip-audit` and secret scanning to CI/CD pipeline (see `docs/ci-cd.md`). | - [ ] |

---

## 4. Code Quality & Maintenance

| ID | Area | Finding | Severity | Suggested fix | Status |
|----|------|---------|----------|---------------|--------|
| D-01 | Backend | No API versioning / deprecation policy visible in routers. | Low | Document API versioning strategy; add `/api/v2` when breaking changes needed. | - [ ] |
| D-02 | Config | `config/` directory is empty — configuration purely env-var based. | Low | Acceptable for 12-factor; consider adding config validation schema at startup. | - [ ] |
| D-03 | Frontend | No `apps/web/README.md`. | Low | Add frontend README with dev commands, env vars, route map. | - [ ] |

---

## 5. Completed Items (reference)

| ID | Area | Finding | Resolution |
|----|------|---------|------------|
| — | Backend | All 20 Alembic migrations (0001–0020) implemented with RLS. | Done |
| — | Backend | Identity, tenancy, authorization, audit, administration, vendors, contracts, forms, vault, documents, trust_ai, privacy_compliance implemented. | Done |
| — | Frontend | React 19 + Router v7 + TanStack Query v5 + Tailwind v4 UI implemented across all modules. | Done |
| — | Infra | Docker Compose, Prometheus, Grafana, Alertmanager, Vault Transit configured. | Done |
| — | Tests | Unit, integration, security, performance (k6), frontend Vitest + Playwright E2E present. | Done |
| — | SDKs | TypeScript SDK, Python SDK, CLI, browser extension present. | Done |

---

## 6. Suggested Working Order

1. **Week 1 — Stability:** A-03 (OpenAPI spec), A-04 (complete `.env`), C-01 (production KMS/SMTP)
2. **Week 2 — Core gaps:** A-01 (Workflow module), B-01 (Billing module)
3. **Week 3 — Frontend:** A-02 (Audit + Settings pages), D-03 (web README)
4. **Week 4 — Enterprise:** B-02 (SAML), B-03 (Notifications), A-05 (Rate limiting)
5. **Week 5 — Production:** C-02 (TLS), C-03 (Alertmanager), C-04 (CI secret scanning)
6. **Week 6 — Polish:** B-04 through B-09, D-01, D-02

---

## 7. Commands Reference

```bash
# Setup
make setup

# Infrastructure
make up
make down
make migrate

# Quality
make lint
make typecheck
make format
make secrets

# Tests
make test-unit
make test-integration
make test

# Backup / restore
make backup FILE=...
make restore FILE=backups/x.dump
```

---

**Sign-off:** When all Critical (A-xxx) and Production (C-xxx) items are checked, the platform is ready for production deployment subject to live credentials and TLS termination.
