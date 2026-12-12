# Changelog

All notable changes to the Rooman Trust Platform are documented in this file.

## [1.1.0-contracts-enterprise] - 2026-12-06

### Added
- **Contracts Enterprise Migration (`0009`):** Extended `contract_template`, `contract`, `contract_version`, `contract_comment`, `contract_approval`, `signature_request`, and `contract_obligation`; added RLS-enforced `contract_redline`, `contract_share_link`, `contract_collaborator`, `contract_notification`, and `contract_notification_preference`.
- **Authoring & Documents:** Predefined templates seeding & preview, safe OOXML `.docx` import/export, multi-page PDF generation, sanitized `rich_html` + draft autosave, and version restore.
- **Collaboration, External Negotiation & Approvals:** Threaded comments, redlining (`accept`/`reject`), collaborator `fill_fields` role, password-protected expiring external share links (`/shared-contract/:token`), parallel approval mode, approval delegation, and contract activity timeline.
- **Signatures, Obligations & Automation:** Sequential/parallel signing order enforcement, signer email notifications, signed PDF retrieval, recurring obligation auto-generation, obligation evidence uploads, contract extensions, lifecycle letters, calendar, analytics, CSV/PDF report exports, and idempotent worker sweeps (`run_periodic_contract_sweeps`).
- **AI Authoring Helpers:** Advisory AI drafting, clause recommendations, and plain-language simplification endpoints + UI.

## [1.0.0-rc1] - 2026-12-06

### Added
- **Platform & Security:** Multi-tenant PostgreSQL Row-Level Security (`trust_app`), Alembic migrations (`0001`–`0008`), JWT/EC P-256 auth + refresh cookies, RBAC authorization policy, append-only audit logging, `TrustedHostMiddleware`, HTTPS redirect enforcement in production, and `[REDACTED]` structured logging.
- **Business Modules:**
  - `vendors`: Onboarding, checklist verification, document upload/AV scan gating, deterministic AI advisory, risk assessment.
  - `contracts`: Templates, clause library, versioning/comparison, comments, approvals, obligations, sandbox signature flow, AI suggestions.
  - `forms`: Dynamic form builder, immutable versioned publishing, AST conditional logic, submissions, 4-eyes review, quarantined/released attachments.
  - `vault`: Envelope encryption (`AES-256-GCM` per-item DEK + AAD), `HashiCorpTransitKmsClient` (`vault:v{N}:...` key rotation, TLS verification, fail-closed production wiring), 4-eyes grants, timed reveal (`no-store`), append-only access log.
  - `documents` & `trust_ai`: Text extraction/chunking, AI job queue, human-only review queue, quota/usage ledger, tenant AI routing policy.
  - `privacy_compliance`: Processing inventory, retention rules, legal holds, deletion assessments (`dry_run: true`), controls & evidence verification, DSAR lifecycle.
- **Frontend (`apps/web`):** Complete Rooman Design System (`Mona Sans`, `#1A1C1E` shell, `#EFEFEF` canvas, Rooman brand tokens, `Charts`, `StatCard`, `PageHeader`, `Icons`) across Auth, Dashboard, Team, Vendors, Contracts, Forms, Vault, Trust AI, and Privacy & Compliance.
- **Operations & Observability:** `SmtpMailer` (STARTTLS + auth, no body/credential logging), Prometheus `/metrics` endpoint, `infrastructure/monitoring/prometheus.yml`, `infrastructure/docker/docker-compose.prod.yml`, `infrastructure/docker/nginx.prod.conf` (rate limiting & security headers), and [docs/production-deployment.md](docs/production-deployment.md).

### Known Limitations / Pending Production Setup
- `platform/integrations` and `modules/workflow` are placeholder packages; `contracts/signature.py` uses a sandbox adapter.
- Frontend `/audit` and `/settings` routes render `ModulePlaceholder`; `administration` tenant suspend/reactivate has backend endpoints without a dedicated `/platform` UI console.
- Production deployment still requires live HashiCorp Vault Transit endpoint/credentials, live SMTP relay credentials, public HTTPS/TLS termination, and Prometheus Alertmanager rules/receivers.
