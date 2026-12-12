# Architecture Overview (developer view)

Authoritative sources: the SDD package (`Rooman_Trust_Development_Pack/03-architecture/…` Steps 3–11). This page is a summary.

- **Modular monolith + async workers.** One deployable backend; modules per Step 11 (`platform/*` and `modules/*`). Workers share domain code and run as separate processes.
- **PostgreSQL authoritative** with shared-schema tenancy: `tenant_id` + forced RLS + non-owner runtime role + transaction-local tenant context (`trust.shared.db.tenant_session`).
- **Async:** transactional outbox → RabbitMQ topic exchange `trust.events`, DLX `trust.dlx`, quorum queues (`trust.bootstrap`, `trust.contracts`); idempotent consumers via `inbox_processed`.
- **Storage:** S3-compatible, tenant-prefixed keys, separate quarantine and released buckets (`trust.shared.files` provides shared upload sniffing, signature scanning, and text extraction across modules).
- **Security defaults:** fail-closed auth stub, strict headers, bounded request size, redacted logs, production refuses placeholder secrets, and Vault envelope encryption uses `KmsVaultKeyProvider` (`HashiCorpTransitKmsClient`) in production.

## Structure decision (reconciling the Step 12 proposal with Steps 10 and 11)
| Proposal | Decision | Reason |
|---|---|---|
| `backend/platform`, `backend/modules`, `backend/shared` at top level | Python package `trust` under `backend/src/trust/{platform,modules,shared}` | Step 10 ADR-023 layout; importable package, enforceable boundaries |
| Separate `frontend/` | `apps/web/` | Avoid two homes for the web app; matches `apps/` convention |
| 5 platform + 5 modules | 6 platform (adds `administration`) + 8 modules (adds `vendors`, `workflow`, `documents`) | Step 11 defines 12 modules incl. Vendor Management, Workflow, Documents, Platform Administration |
| `tests/e2e` | Playwright specs in `apps/web/e2e` | Tool resolution; `tests/e2e/README.md` points there |
| Async SQLAlchemy | Sync SQLAlchemy 2.1 + psycopg3 for bootstrap | Simplest correct tenant-transaction handling; revisit with POC-1 |

Recorded as ADR-027 in the SDD package.

## Known simplifications & module status
- Python 3.12 is used (3.14 not yet validated, POC-1). CI runs a non-blocking 3.14 job.
- The compose PostgreSQL superuser (`trust_owner`) is the migration owner; production must use a non-superuser owner.
- Images use floating tags (`latest`/major); pin by digest in CI (VERSION-POLICY).
- MinIO is a *reference* only; the community image situation and AGPL licence need review (use the `ObjectStore` port to swap).
- Implemented migrations span `0001` through `0009` covering platform tenancy/identity/authorization/audit, `vendors`, `contracts` (incl. `0009` enterprise authoring, redlining, external share links, parallel/delegated approvals, notifications), `forms`, `vault`, `trust_ai` + `documents`, and `privacy_compliance`.
- `backend/src/trust/platform/integrations` and `backend/src/trust/modules/workflow` remain placeholder packages; `contracts/signature.py` uses a sandbox signature adapter; `apps/web` `/audit` and `/settings` routes render `ModulePlaceholder`.
