# Rooman Trust — Real-Browser Workflow Validation Report

**Repository:** `srujanrooman/rooman-trust-platform` (`main` @ `72f18f1` + consolidated remediation, Alembic head `0021`)  
**Validation Method:** Interactive real-browser automation via **Playwright Chromium** (authorized fallback after Chrome `158.0.8127.108` did not expose `DevToolsActivePort`) against the live local Docker Compose stack — **zero API mocks or route interceptions**.

---

## 1. Environment Details

- **Frontend URL:** `http://127.0.0.1:5173` (`rooman-trust-platform-web-1`, Nginx serving `apps/web/dist`)
- **Backend API URL:** `http://127.0.0.1:8000` (`rooman-trust-platform-api-1`, Uvicorn, `healthy`)
- **Database & Infra:** PostgreSQL (`pgvector/pgvector:pg18`, `healthy`), RabbitMQ (`rabbitmq:4-management`, `healthy`), MinIO (`healthy`), Worker (`python -m trust.workers`, `healthy`)
- **Environment Mode:** `TRUST_ENV=development` (`.env`), local file mailer (`./data/dev-mailbox`), `SandboxSignatureAdapter`, `EnvVaultKeyProvider`
- **Safety Confirmation:** Local isolated development stack only; no production data, real emails, real payments, or live external integrations were triggered; existing DB/volumes/backups/`.env`/`debug.log` were preserved untouched.

---

## 2. Test Company Creation

- **Target Company:** `Rooman Demo Industries`
- **Route:** `/register` (`RegisterPage`)
- **Result:** **PARTIAL** — `POST /api/v1/auth/register` returned `202 Accepted`, creating the tenant and admin account, followed by `POST /api/v1/auth/login` (`200 OK`) into `DashboardPage` (`/`).
- **UI Field Gap Found:** `RegisterPage` only provides 4 fields (`Organization name`, `Display name`, `Email`, `Password`). Requested company profile fields (`Company code`, `Industry`, `Company size`, `Country`, `State`, `City`, `Website`) **do not exist** in the registration UI or tenant settings UI.
- **Initial Dashboard State:** `DashboardPage` loaded cleanly with `0` counts, `Tenant Isolated` badge, `RDI Admin · Tenant Admin` header, and `rooman-trust-app` metadata (`200 OK` on `/api/v1/auth/me`, `/api/v1/meta`, `/api/v1/ai/usage`, `/api/v1/workspace/dashboard`).

---

## 3. Test Users and Roles

| Role / Purpose | Email (Synthetic) | Status | Notes |
|---|---|---|---|
| **Tenant Admin (Org 1)** | `admin.rdi.737451@example.com` | **PASS** | Created via `/register`, logged in via `/login` |
| **Invited Member (Org 1)** | `member.rdi.737451@example.com` | **PASS** (invite sent) | `POST /api/v1/invitations -> 201` (dev file mailer, no real email sent) |
| **Custom Role** | `RDI Custom Auditor` | **PARTIAL** | Created on `/team`; backend `_system_roles()` rejects assigning custom roles to members/invites |
| **Isolation Tenant Admin (Org 2)** | `admin.iso.643871@example.com` | **PASS** | Created `Rooman Isolation Test Co` in isolated browser context |

---

## 4. Sample Data Created in `Rooman Demo Industries`

- **Vendors (`3` created):**
  1. `Karnataka Industrial Supplies` (`contact@kis.example.com`, `IN`, `manufacturing`, tax ID `29AABCR1234F1Z5`)
  2. `Bengaluru Office Systems` (`contact@bos.example.com`, `IN`, `it_hardware`)
  3. `South India Logistics` (`contact@sil.example.com`, `IN`, `logistics`)
  - Plus assigned Due Diligence assessment (`ISO 27001 & DPDP Assessment`) and ran Risk Assessment (`Suggested tier: medium (score 50, advisory)`).
- **Contracts (`0` created):** Predefined contract templates seeded (`POST /api/v1/contract-templates/seed-predefined -> 200`), **but** contract creation was **BLOCKED** because the `Create contract` dropdown (`Select active vendor…`) only lists `active` vendors, and newly created vendors remain in `draft` until an invited external vendor accepts and submits documents.
- **Forms (`4` created):**
  1. `Vendor Registration Form` (`vendor-reg-rdi`)
  2. `Employee Equipment Request Form` (`equip-req-rdi`)
  3. `Purchase Approval Form` (`purchase-appr-rdi`)
  4. `Supplier safety checklist with company name and inspection date` (`ai-7971ecd8b5`, created via `AI Form Generator` deterministic fallback)
- **Vault (`3` created, dummy values only):**
  1. `Test Database Credential` (`api_key`, AES-256-GCM encrypted)
  2. `Test SMTP Configuration` (`api_key`, AES-256-GCM encrypted)
  3. `Test Vendor Portal Credential` (`api_key`, AES-256-GCM encrypted)
- **Privacy & Compliance:** Visited `/compliance`, `/compliance/holds`, `/compliance/retention`, `/compliance/controls`, `/compliance/inventory` (`200 OK` on list endpoints).

---

## 5. Module-by-Module Results

| Module | Features Attempted | Passed | Failed | Partial | Blocked | Not Tested |
|---|---:|---:|---:|---:|---:|---:|
| Authentication & Identity | 3 | 2 | 0 | 1 | 0 | 0 |
| Dashboard & Workspace | 2 | 2 | 0 | 0 | 0 | 0 |
| Team, Roles & Security | 4 | 2 | 0 | 2 | 0 | 0 |
| Vendors & Risk Management | 5 | 3 | 0 | 1 | 1 | 0 |
| Contracts & Signing | 4 | 1 | 0 | 0 | 3 | 0 |
| Forms (Builder, AI Gen, Submissions, Portal) | 6 | 3 | 0 | 2 | 0 | 1 |
| Forms Payments | 1 | 0 | 0 | 0 | 1 | 0 |
| Vault (CRUD, Health, Security Dashboard) | 5 | 4 | 0 | 0 | 1 | 0 |
| Trust AI | 2 | 1 | 0 | 0 | 1 | 0 |
| Privacy & Compliance | 5 | 4 | 0 | 1 | 0 | 0 |
| Audit & Settings (`/audit`, `/settings`) | 2 | 0 | 2 | 0 | 0 | 0 |
| Multi-Tenant Isolation | 5 | 5 | 0 | 0 | 0 | 0 |
| **TOTAL (Baseline Pre-Remediation)** | **44** | **27** | **2** | **7** | **7** | **1** |

---

## 6. Connected Workflow Results

1. **Workflow 1 — Vendor Onboarding → Contract:** **BLOCKED** at vendor approval. Creating a vendor sets status `draft`; internal admin cannot submit it (`409 cannot approve a vendor in state draft` on `start-review` and `approve`), so `Active vendor` stayed empty on `/contracts`.
2. **Workflow 2 — Contract Lifecycle & Sandbox Signing:** **BLOCKED** by Workflow 1 (no `active` vendor available in `/contracts` dropdown). Template seeding (`seed-predefined`) succeeded (`200 OK`).
3. **Workflow 3 — Form Lifecycle (Create → AI Gen → Builder → Publish → Submissions):** **PARTIAL**. All 3 manual forms + 1 AI-generated form created and persisted; Builder opened cleanly and showed the `Confirm Publish` confirmation banner; Submissions Inbox, Analytics, and Portal & API Keys pages loaded cleanly (`200 OK`). Public submission on `/f/:token` was not completed because `Confirm Publish` was not clicked after `Publish`.
4. **Workflow 4 — Purchase Workflow & Mock Payment:** **BLOCKED**. `Purchase Approval Form` was created, but **zero Payments/Order/Checkout UI exists** in `apps/web`.
5. **Workflow 5 — Vault Lifecycle:** **PARTIAL**. Created all 3 encrypted Vault items, verified `/vault/health` (`100%`, `3 active secret(s)`), opened item detail, and verified `/security-dashboard` + `Verify Audit Chain`. Reveal was **BLOCKED** by design because `Tenant Admin` lacks `vault.item.reveal` (requires `vault_revealer` role + 4-eyes grant).
6. **Workflow 6 — Compliance Workflow:** **PASS / PARTIAL**. `/compliance`, `/compliance/holds`, `/compliance/retention`, `/compliance/controls`, `/compliance/inventory` all rendered cleanly (`200 OK`). Retention destructive execution blocked by design (`dry_run` only).
7. **Workflow 7 — Team & Permissions:** **PARTIAL**. Member invitation (`201`) and custom role creation worked; custom role assignment is blocked by backend `_system_roles()`.

---

## 7. Browser Console, Network & Persistence Findings

- **Uncaught JS Exceptions (`pageerror`):** **`0`** across all visited pages.
- **Console / HTTP `>=400` Findings:**
  1. `POST /api/v1/auth/refresh -> 401`: Expected on initial unauthenticated `/login` & `/register` load, **plus** observed once during rapid `page.goto()` + immediate `page.reload()` (rotating refresh token race/replay detection).
  2. `POST /api/v1/vendors/{id}/onboarding/start-review -> 409` and `.../approve -> 409`: Returned `cannot approve a vendor in state draft` (also surfaced clearly in the UI alert banner).
- **Persistence After Reload (`page.reload()`):** Verified **PASS** for Vendors (`hasVendor: true`), Forms (`hasForm: true`), and Vault (`hasVault: true`) once initial page load settled before reloading.

---

## 8. Multi-Tenant Isolation Findings

- Created a second isolated tenant **Rooman Isolation Test Co** (`admin.iso.643871@example.com`) in a separate browser context.
- Verified `/vendors`, `/contracts`, `/forms`, `/vault`, and `/compliance`: **`leaks: []`** — zero records from **Rooman Demo Industries** were visible.

---

## 9. Visual, UX & Workflow Issues Requiring Fixes

1. **Sticky Header Overlap (`07-contracts.png`, `06-vendor-detail.png`):** The sticky breadcrumb/user header bar (`Rooman Trust / Contracts` + `Tenant Isolated`) visually overlaps scrolled form cards underneath it.
2. **Vendor Internal Onboarding Deadlock (`06-vendor-detail.png`):** An internal admin creating a vendor in-app has no `Submit` button and cannot approve it without first inviting an external vendor user to log in and upload 3 mandatory documents.
3. **`/audit` and `/settings` Sidebar Links (`App.tsx`, `Shell.tsx`):** Both render `<ModulePlaceholder />` ("not yet configured").
4. **`/enterprise-identity` Broken Link:** Contains `<Link to="/members">` (404) instead of `/team`.
5. **Rapid Reload Refresh-Token Race:** Calling `page.reload()` while `/api/v1/auth/refresh` is in flight triggers refresh-token replay detection (`401`) and logs the user out.
6. **Missing UIs Confirmed Live:** No registration profile fields (company code/industry/size/address), no Forms Payments UI, no Trust AI job-creation UI.

---

## 10. Evidence & Screenshots Captured

All 18 full-page screenshots are saved under `screenshots/validation/` in the conversation artifact directory:
- `01-register-before.png`, `01-register-after.png`, `02-dashboard.png`, `03-team.png`, `04-security-settings.png`
- `05-vendors.png`, `06-vendor-detail.png`, `06b-vendor-enterprise.png`
- `07-contracts.png`, `09-forms.png`, `10-form-builder.png`, `11-submissions.png`
- `12-vault.png`, `12b-vault-detail.png`, `13-vault-health.png`, `14-security-dashboard.png`
- `15-ai-review.png`, `16-compliance.png`, `16b-legal-holds.png`, `16c-retention.png`, `17-tenant2-isolation.png`
- Post-remediation Phase 4 screenshots: `18-audit-page.png`, `19-settings-page.png`, `20-vendor-detail.png`, `21-forms-payments.png`, `22-trust-ai-job.png`, `23-cross-tenant-isolation.png`

---

## 11. Consolidated Verification & Remediation (A-01–A-05 & Phase 3–4)

### Earlier Changes Verified & Reconciled (A-01 through A-05)

| ID | Scope | Initial State Found | Remediation Applied & Verified Result |
|---|---|---|---|
| **A-01** | Workflow module (`trust.modules.workflow`) | Models did not inherit `Base`, no Alembic migration/RLS, missing `pydantic` imports, non-existent `enterprise` import, wrong `check_perm`/`get_principal` imports, unmounted in `app.py`, 5 routes vs claimed 6 | Converted `Workflow` and added `WorkflowTask` on SQLAlchemy `Base`; created Alembic migration `0021_workflow_tables` with `trust_app` grants and `tenant_isolation` RLS; fixed `authorize(p, "workflow.task.complete")`, `record_tenant_event`, `DomainError` subclasses, and 6 routes (`POST/GET /workflows`, `GET /workflows/{id}`, `POST /workflows/{id}/tasks`, `POST .../tasks/{task_id}/complete`, `POST .../transitions`); mounted in `app.py` and verified live (`201`, `409` on unmet prerequisite task or invalid transition, `200` after task completion) |
| **A-02** | `/audit` and `/settings` UI + API | Broken React hooks inside `queryFn`, missing component imports (`LabelHtml`, `Table`, `SelectOption`), non-existent `CardBody`/`api`, and an insecure recursive `GET /api/v1/settings` in `identity/router.py` exposing platform settings | Removed `GET /api/v1/settings` from `identity/router.py`; enhanced `GET /api/v1/audit-events` with `offset`, `resource_kind`, and `total`; rewrote `AuditPage.tsx` and `SettingsPage.tsx` (wired to `/api/v1/tenants/current` and `/api/v1/tenants/current/settings` for `vendor_four_eyes`, `contract_four_eyes`, `contract_approval_threshold`, `ai_routing_policy`) and verified live |
| **A-03** | OpenAPI schema (`docs/openapi/openapi.json`) | 296 paths matched pre-fix `create_app().openapi()` | Regenerated `docs/openapi/openapi.json` after mounting `workflow_router` and removing `/api/v1/settings` (**300 paths**, 0 drift) |
| **A-04** | Environment config (`.env` vs `.env.example`) | Confirmed 34 matching keys (`TRUST_ENV` through `TRUST_VAULT_MASTER_KEY`) | Verified parity without exposing secret values |
| **A-05** | Rate limiter (`trust.shared.rate_limiter`) | Not wired to any endpoint or `app.py`; `redis` optional/not installed in `.venv`; `redis` service in `docker-compose.yml` under `profiles: ["cache"]`; `rate_limit_dependency` called `.decode()` on `str` headers and raised raw `Exception` | Fixed `rate_limit_dependency` string header handling, inherited `RateLimitExceeded` from `RateLimited` (HTTP 429 `problem+json`), allowed injected client in `RateLimiter.__init__`, and added unit test; noted utility remains opt-in (not globally wired into `app.py`) |

### Phase 3 Defect Fixes & Phase 4 Re-Validation

- **Vendor Internal Onboarding:** Added `"submit-internal"` transition (`draft` / `changes_requested` → `submitted`, permission `vendor.manage`) in `vendors/catalogue.py` & `vendors/service.py`, preserving external `submit` isolation and full profile/contact/document completeness checks; added `"Submit for review"` button in `apps/web/src/modules/vendors/pages.tsx`.
- **Auth Refresh-Token Reload Race:** Added a 3-second concurrent/reload grace window in `trust.platform.identity.service.refresh` (`auth.refresh_grace_reissue` audit event) while preserving replay revocation (`refresh_reuse_detected`) outside the 3s window; verified rapid `page.reload()` stays authenticated.
- **Navigation & Sticky Header:** Fixed `/members` → `/team` in `EnterpriseIdentityPage.tsx`; updated `Shell.tsx` sticky header (`z-30`, solid surface) and `index.css` (`scroll-padding-top: 5rem`). Also fixed pre-existing TypeScript errors in `ContractDetailPage.tsx`.
- **Forms Payments & Trust AI UIs:** Added `FormOrdersSection` (`mock_local` sandbox adapter, blocked in `production`) to `FormBuilderPage.tsx` (`unit_amount_minor` payload, `Simulate Paid`, `Reconcile`) and `Submit AI Analysis Job` (`New AI Job`) to `AiOverviewPage.tsx`.
- **Automated & Live-Browser Verification Results:**
  - Frontend: `tsc -b --noEmit` (0 errors), `eslint .` (0 errors), `vitest run` (**16 files / 65 tests passed**), `vite build` (passed).
  - Backend: `ruff check` on all modified files (0 errors), `mypy` on 10 modified/created backend files (0 errors), `pytest tests/unit/ -q` (**172 passed, 1 pre-existing `.env` `TRUST_MAILER=file` conflict in `test_ollama_provider_production_blocks_public_url_and_handles_failure`**).
  - Live-browser Playwright Chromium (`http://127.0.0.1:5173` against rebuilt `migrate`, `api`, `worker`, `web`): **10/10 Phase 4 checks passed**, `0` uncaught `pageErrors`, `0` 5xx `httpErrors`, and **Cross-Tenant Isolation (UI + API)** confirmed (`Rooman Isolation Test Co` saw `0` RDI vendors, `404` on direct RDI vendor/form API reads, and `0` workflows).
- **Intentional Security Restrictions Preserved:** `vault.item.reveal` remains excluded from `tenant_admin` (requires `vault_revealer` + 4-eyes grant + step-up); `mock_local` payment adapter remains disabled in `production`.
