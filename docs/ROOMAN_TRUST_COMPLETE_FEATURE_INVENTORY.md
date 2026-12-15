# Rooman Trust — Complete Feature Discovery and Implementation Audit

**Repository:** `srujanrooman/rooman-trust-platform`  
**Baseline Audited:** Branch `main` · Commit `72f18f1f181e19f933c57ba784c4c73d77d582cc` (`72f18f1`) · Alembic Head `0020`  
**Audit Type:** Read-only code, schema, router, UI, worker, client, and infrastructure inspection (zero files modified, zero tests executed).

---

## 1. Executive Summary

Rooman Trust is an enterprise multi-tenant SaaS platform built as a Python/FastAPI modular monolith (`backend/src/trust/`) backed by PostgreSQL 18 (`pgvector/pgvector:pg18`) with forced Row-Level Security (RLS), RabbitMQ, MinIO/S3 object storage, a React 19 + TypeScript + Vite web frontend (`apps/web/`), a Chromium MV3 browser extension (`apps/browser-extension/`), a Flutter cross-platform app (`apps/vault_app/`), Python/TypeScript SDKs, a Python CLI, a Terraform provider, a Kubernetes sync library/CRD, and Prometheus/Alertmanager/Grafana monitoring.

Across the entire repository, **362 FastAPI route decorators** (361 HTTP + 1 WebSocket), **108 SQLAlchemy ORM tables** across **20 sequential Alembic migrations (`0001`–`0020`)**, **46 React routes**, and **9 client/infra packages** were inspected.

### Key Architectural & Functional Highlights
- **Strong Core Foundations:** Multi-tenant isolation (`tenant_session` + `FORCE ROW LEVEL SECURITY` on tenant tables), Argon2id password hashing, ES256 JWT + rotating `httpOnly` refresh cookies, 45 granular RBAC permissions, AES-256-GCM envelope encryption (`trust.shared.vault_crypto`) with HashiCorp Vault Transit KMS support, SSRF/DNS-pinning (`trust.shared.http_security`), and hash-chained `SecurityEvent` auditing are genuinely implemented in code.
- **Substantial End-to-End Business Modules:** Core Vendors, Contracts, Forms Builder/Submissions, Vault Secrets/Grants/4-Eyes/JIT Reveal, Rooman Sign, Privacy & Compliance (DSARs, Legal Holds, Controls, Evidence, RoPA), Workspace Dashboard/Search, and Security Audit/SIEM are implemented end-to-end.
- **Critical Gaps & Disconnected Workflows Found by Code Inspection:**
  1. **Placeholder Modules & Routes:** `modules/workflow` is an empty placeholder (`__init__.py` only); `apps/web` sidebar routes `/audit` and `/settings` still render `<ModulePlaceholder />`.
  2. **Unwired Background Pipelines:** `trust_ai` (`execute_job`) has no background worker consumer and **zero** seeded `prompt_template` rows (submitted AI jobs remain `queued` forever); `modules/documents` (`extract_and_index_document`) has no HTTP router, no UI, and no runtime caller; `FormReport` scheduled reports, `SiemDelivery` retries, `PlatformWebhookDelivery` retries, and `DirectoryConnection` scheduled syncs are not invoked by `workers/runner.py`.
  3. **Confirmed Runtime / Schema Bugs:**
     - `ContractDetailPage.tsx` (lines 786, 789, 802) references undeclared `showCollabForm`/`setShowCollabForm` (`ReferenceError` crash for internal editors).
     - `ContractNegotiationRound` (`contract_negotiation_round` in `contracts/models.py:381`) has **no Alembic migration**.
     - `tenancy/service.py` resolves `role_keys` via `_system_roles()` (`Role.tenant_id.is_(None)`), preventing assignment of custom tenant roles (`0019`) to members or invitations.
     - Migration `0020` drops `ck_vendor_ck_vendor_status` / `ck_vendor_ck_vendor_risk_tier` instead of `0003`'s `ck_vendor_status` / `ck_vendor_risk_tier`.
     - `VaultHealthPage.tsx` reads `f.item_id` (backend returns `id`), displays `score/4` (backend returns `0..100`), and sends `disallow_reuse` (backend expects `forbid_reuse`).
     - `SecurityDashboardPage.tsx` audit export link uses raw `<a href>` without Bearer auth (`401`).
     - `EnterpriseIdentityPage.tsx` links to `/members` (404; route is `/team`).
     - `PopupApp.tsx` "Open Vault" opens `apiBaseUrl` (`:8000`) instead of web UI (`:5173`).
  4. **Mocked / Unconfigured External Integrations:** `contracts/execution.py` hardcodes `SandboxSignatureAdapter()` (`WebhookHttpSignatureAdapter` is unreachable); `ApprovedCloudProvider` (Anthropic/OpenAI) is transport-only (`https://api.cloud.invalid`); Stripe/Razorpay payment adapters have no live checkout/reconcile HTTP calls; `ldap3` is undeclared in `pyproject.toml`; `linux_ssh` API omits `ssh_known_hosts`; `active_directory_adapter` lacks bind credentials; Kubernetes controller lacks a runnable daemon loop and concrete `K8sSecretWriter`; Grafana has no provisioned dashboards.

---

## 2. Complete Module Inventory

All 30 requested areas plus additional discovered components:

| # | Module / Area | Backend Location | Frontend / Client Location |
|---|---|---|---|
| 1 | Authentication & Identity Management | `backend/src/trust/platform/identity/{router,service,auth,tokens,passwords,oidc}.py` | `apps/web/src/modules/identity/pages.tsx`, `services/auth.tsx` |
| 2 | Tenant Management | `backend/src/trust/platform/tenancy/{router,service,models}.py` | `apps/web/src/modules/identity/MembersPage.tsx`, `trust_ai/AiSettingsPage.tsx` |
| 3 | Dashboard & Workspace | `backend/src/trust/api/workspace/{router,service}.py` | `apps/web/src/modules/pages.tsx` (`DashboardPage`) |
| 4 | Team & Member Management | `backend/src/trust/platform/tenancy/{router,service}.py` | `apps/web/src/modules/identity/MembersPage.tsx` |
| 5 | Roles & Permissions | `backend/src/trust/platform/authorization/{catalogue,models,policy}.py`, `tenancy/service.py` | `apps/web/src/modules/identity/MembersPage.tsx` |
| 6 | MFA & Security Settings | `backend/src/trust/platform/identity/{mfa,devices,router}.py` | `apps/web/src/modules/vault/SecuritySettingsPage.tsx`, `LoginPage.tsx` |
| 7 | Vendors & Vendor Risk Management | `backend/src/trust/modules/vendors/{router,service,enterprise,risk,analysis,ai_adapter,models,catalogue}.py` | `apps/web/src/modules/vendors/pages.tsx` |
| 8 | Contracts | `backend/src/trust/modules/contracts/{router,service,enterprise,execution,signature,templates,documents,analysis,events,models}.py` | `apps/web/src/modules/contracts/{pages,ContractDetailPage,ContractDetailEnterpriseSection,ContractsEnterprisePanels,RichContractEditor,ContractTemplatesPage,ExternalSharePage}.tsx` |
| 9 | Forms Builder | `backend/src/trust/modules/forms/{router,service,schema,ai_gen,prefill,models}.py` | `apps/web/src/modules/forms/{FormsPage,FormBuilderPage,conditions}.tsx` |
| 10 | Forms Submissions | `backend/src/trust/modules/forms/{router,submissions,enterprise,attachments,quizzes,retention,crypto}.py` | `apps/web/src/modules/forms/{SubmissionsPage,SubmissionDetailPage,FormSubmitPage,PublicFormPage,AttachmentPanel}.tsx` |
| 11 | Forms Analytics & Reporting | `backend/src/trust/modules/forms/analytics.py` | `apps/web/src/modules/forms/FormAnalyticsPage.tsx` |
| 12 | Forms Payments | `backend/src/trust/modules/forms/payments.py` | `apps/web/src/modules/forms/api.ts` (API client only; no UI) |
| 13 | Forms Approvals | `backend/src/trust/modules/forms/{submissions,enterprise}.py` | `apps/web/src/modules/forms/SubmissionDetailPage.tsx` |
| 14 | Forms Webhooks, Portal & API | `backend/src/trust/modules/forms/{enterprise,portal}.py`, `platform/integrations/`, `api/integrations_router.py` | `apps/web/src/modules/forms/FormPortalIntegrationsPage.tsx` |
| 15 | Forms Offline Capabilities | `backend/src/trust/modules/forms/submissions.py` (`client_submission_id` dedup) | `apps/web/src/modules/forms/{offline.ts,PublicFormPage.tsx}` |
| 16 | Vault (Secrets & KMS) | `backend/src/trust/modules/vault/{router,service,models}.py`, `shared/{vault_crypto,kms_transit}.py` | `apps/web/src/modules/vault/{VaultPage,VaultItemDetailPage}.tsx` |
| 17 | Password Management & Rotation | `backend/src/trust/modules/vault/credentials.py` | `apps/web/src/modules/vault/{VaultHealthPage,VaultItemDetailPage}.tsx` |
| 18 | Secret Sharing & JIT Reveal | `backend/src/trust/modules/vault/{grants,service}.py`, `platform/enterprise_identity/groups.py` | `apps/web/src/modules/vault/VaultItemDetailPage.tsx`, `identity/EnterpriseIdentityPage.tsx` |
| 19 | Vault Security, MFA & Enterprise Identity | `backend/src/trust/platform/enterprise_identity/{router,scim,directory,groups,models}.py`, `identity/mfa.py` | `apps/web/src/modules/vault/SecuritySettingsPage.tsx`, `identity/EnterpriseIdentityPage.tsx` |
| 20 | Vault Audit & SIEM | `backend/src/trust/platform/security_audit/{router,service,exports,alerts,siem,redaction,models}.py` | `apps/web/src/modules/vault/SecurityDashboardPage.tsx` |
| 21 | Vault Browser Extension | `apps/browser-extension/` (Manifest V3) | `apps/browser-extension/src/{popup,options,content,background}/` |
| 22 | Vault Flutter Applications | `apps/vault_app/` (Android, iOS, Windows, macOS, Linux) | `apps/vault_app/lib/{core,screens}/` |
| 23 | Vault CLI & SDKs | `packages/cli/`, `packages/sdk-python/`, `packages/sdk-ts/` | CLI / Python & TypeScript libraries |
| 24 | Trust AI | `backend/src/trust/modules/trust_ai/{router,gateway,providers,prompts,routing,tasks,models}.py`, `api/ai_wiring.py` | `apps/web/src/modules/trust_ai/{AiOverviewPage,AiReviewQueuePage,AiResultDetailPage,AiSettingsPage}.tsx` |
| 25 | Privacy & Compliance | `backend/src/trust/modules/privacy_compliance/{router,dsar,holds,retention,assessments,inventory,controls,evidence,models}.py` | `apps/web/src/modules/privacy_compliance/{ComplianceOverviewPage,DsarDetailPage,ControlsPage,ControlDetailPage,LegalHoldsPage,RetentionPage,InventoryPage,EvidenceSection}.tsx` |
| 26 | Document Management | `backend/src/trust/modules/documents/{service,extractor,access,events,models}.py` | None (`MISSING`) |
| 27 | Integrations (Platform) | `backend/src/trust/platform/integrations/{models,service}.py`, `api/integrations_router.py` | `apps/web/src/modules/forms/FormPortalIntegrationsPage.tsx` (Forms-scoped only) |
| 28 | Notifications & Email | `backend/src/trust/platform/identity/mailer.py`, `security_audit/alerts.py`, `contracts/enterprise.py`, `forms/enterprise.py` | `SecurityDashboardPage.tsx`, `ContractsEnterprisePanels.tsx` |
| 29 | Audit Logs | `backend/src/trust/platform/audit/{router,service,models}.py`, `security_audit/` | `/audit` (`ModulePlaceholder`), `/security-dashboard` (`SecurityDashboardPage.tsx`) |
| 30 | Administration & Platform Settings | `backend/src/trust/platform/administration/{router,service}.py`, `tenancy/router.py` | `/settings` (`ModulePlaceholder`), `MembersPage.tsx` (vault_revealer only) |
| 31 | **Rooman Sign** *(Discovered)* | `backend/src/trust/platform/sign/{router,service,models}.py` | `apps/web/src/modules/contracts/SignPortalPage.tsx` |
| 32 | **Workflow** *(Discovered Placeholder)* | `backend/src/trust/modules/workflow/__init__.py` | None (`MISSING`) |
| 33 | **Background Workers & Outbox** *(Discovered)* | `backend/src/trust/workers/runner.py`, `shared/outbox.py`, `apps/workers/main.py` | N/A |
| 34 | **Infrastructure, IaC & Monitoring** *(Discovered)* | `integrations/{terraform-provider-rooman-vault,kubernetes}/`, `infrastructure/{monitoring,vault,docker}/`, `docker-compose.yml` | Grafana (unprovisioned), Prometheus, Alertmanager |

---

## 3. Feature-by-Feature Implementation Status

> **Status Legend:** `FULLY IMPLEMENTED` · `PARTIALLY IMPLEMENTED` · `SCAFFOLDED` · `MOCKED` · `UNCONFIGURED` · `MISSING` · `NOT VERIFIED`

### 3.1 Authentication & Identity Management
| Feature | What It Does | Frontend | Backend Endpoint & Service | DB Model & Migration | Permissions & RLS | External / Config Dep. | E2E Usable? | Status |
|---|---|---|---|---|---|---|---|---|
| **Org Signup / Registration** | Creates Tenant, User, Membership, `tenant_admin` role | `RegisterPage` (`/register`) | `POST /api/v1/auth/register` (`identity/router.py`, `tenancy.register_organization`) | `tenant`, `app_user`, `membership`, `membership_role` (`0001`, `0002`) | Public; `membership` RLS `tenant_isolation` | Optional SMTP for email verification | Yes | `FULLY IMPLEMENTED` |
| **Login, Refresh, Logout & JWKS** | Argon2id auth, ES256 JWT, rotating refresh cookie, lockout | `LoginPage` (`/login`), `auth.tsx`, `api.ts`, `Shell.tsx` | `POST /api/v1/auth/{login,refresh,logout}`, `GET /api/v1/auth/me`, `GET /.well-known/jwks.json` | `app_user`, `auth_session` (`0002`, `0014`) | Authenticated (`get_principal`); `user_session` | `TRUST_JWT_PRIVATE_KEY_PEM` in prod | Yes | `FULLY IMPLEMENTED` |
| **Email Verification** | Verifies signed token on registration | **No UI** (`/verify-email` route missing in `App.tsx`) | `POST /api/v1/auth/verify-email` (`identity/service.py`) | `email_verification_token` (`0002`) | Token-bound | Mailer (`smtp`/`file`/`log`) | No (link hits 404) | `PARTIALLY IMPLEMENTED` |
| **Password Reset Flow** | Enumeration-safe reset email & confirmation | `ForgotPasswordPage`, `ResetPasswordPage` | `POST /api/v1/auth/password-reset/{request,confirm}` | `password_reset_token` (`0002`) | Public / token-bound | Mailer (`smtp`/`file`/`log`) | Yes (with mailer) | `FULLY IMPLEMENTED` |
| **Profile Update & Password Change** | Updates display name; rotates password & revokes other sessions | `SecuritySettingsPage` (`/security`) | `PATCH /api/v1/auth/me`, `POST /api/v1/auth/change-password` | `app_user`, `auth_session` (`0002`) | Authenticated human | None | Yes | `FULLY IMPLEMENTED` |
| **OIDC / Federated ID-Token Exchange** | Validates RS256/ES256 ID token against trusted JWKS | **No UI** (no SSO button) | `POST /api/v1/auth/oidc/exchange` (`identity/oidc.py`) | `external_identity` (`0002`) | Public token exchange | `TRUST_OIDC_TRUSTED_ISSUERS` | API-only | `PARTIALLY IMPLEMENTED` |

### 3.2 Tenant Management, Team & Roles/Permissions
| Feature | What It Does | Frontend | Backend Endpoint & Service | DB Model & Migration | Permissions & RLS | External / Config Dep. | E2E Usable? | Status |
|---|---|---|---|---|---|---|---|---|
| **Multi-Tenant Switching** | Switches active tenant & mints new session | **No UI** (`Shell.tsx` static tenant label) | `POST /api/v1/auth/switch-tenant` (`identity/service.py`) | `membership`, `auth_session` (`0002`) | Authenticated | None | API-only | `PARTIALLY IMPLEMENTED` |
| **Tenant Settings** | Updates `vendor_four_eyes`, `contract_four_eyes`, `contract_approval_threshold`, `ai_routing_policy` | `AiSettingsPage` (`/ai-review/settings`, `ai_routing_policy` only) | `GET /api/v1/tenants/current`, `PUT /api/v1/tenants/current/settings` | `tenant` (`0001`, `0007`) | `tenant.admin`; tenant-scoped | None | Partial (`ai_routing_policy` only) | `PARTIALLY IMPLEMENTED` |
| **Member Listing, Status & Invitations** | Invite, accept, suspend/reactivate members | `MembersPage` (`/team`), `AcceptInvitationPage` (`/accept-invitation`) | `GET /members`, `PUT /members/{id}/status`, `GET/POST/DELETE /invitations`, `POST /invitations/accept` | `membership`, `invitation` (`0002`) | `user.read`, `user.manage`; RLS `tenant_isolation` | Mailer for invite links | Yes | `FULLY IMPLEMENTED` |
| **Built-in Role Assignment** | Assigns 8 built-in roles (45 permissions) | `MembersPage` (`/team`, single-role select) | `PUT /api/v1/members/{id}/roles` (`tenancy/service.py`) | `role`, `role_permission`, `membership_role`, `permission` (`0002`) | `role.assign` + `can_grant` escalation guard | None | Yes (system roles) | `FULLY IMPLEMENTED` |
| **Custom Tenant RBAC Roles** | Create, edit, delete custom tenant roles | `MembersPage` (`/team` — create/delete only, no edit) | `GET/POST /roles`, `PUT/DELETE /roles/{id}`, `GET /permissions` | `role`, `role_permission` (`0002`, `0019`) | `role.assign` / `tenant.admin`; `0019` `FORCE RLS` | None | **Broken assignment** (`_system_roles` rejects custom roles) | `PARTIALLY IMPLEMENTED` |

### 3.3 Dashboard & Workspace
| Feature | What It Does | Frontend | Backend Endpoint & Service | DB Model & Migration | Permissions & RLS | External / Config Dep. | E2E Usable? | Status |
|---|---|---|---|---|---|---|---|---|
| **Cross-Module Workspace Dashboard** | Aggregates KPIs, pending approvals, deadlines, alerts, audit timeline | `DashboardPage` (`/`) | `GET /api/v1/workspace/dashboard` (`api/workspace/service.py`) | Queries all module tables in `tenant_session` | Permission-filtered per module; RLS enforced | None | Yes (counts `PlatformWebhookDelivery` `failed` instead of `retrying`) | `FULLY IMPLEMENTED` |
| **Global Workspace Search** | Searches contracts, forms, submissions, vendors, docs, users, vault metadata | `DashboardPage` (`/`, search bar + category filter) | `GET /api/v1/workspace/search` (`api/workspace/service.py`) | `contract`, `form`, `vendor`, `vendor_document`, `vault_item`, `app_user` | Permission-filtered; never returns Vault secrets | None | Yes | `FULLY IMPLEMENTED` |

### 3.4 MFA, Step-Up & Security Settings
| Feature | What It Does | Frontend | Backend Endpoint & Service | DB Model & Migration | Permissions & RLS | External / Config Dep. | E2E Usable? | Status |
|---|---|---|---|---|---|---|---|---|
| **TOTP MFA & Recovery Codes** | Enroll QR/secret, verify code, 10 Argon2 recovery codes, login challenge | `SecuritySettingsPage` (`/security`), `LoginPage` | `GET /auth/mfa/status`, `POST /auth/mfa/totp/{enroll,verify}`, `DELETE /auth/mfa/totp` | `user_mfa_totp`, `user_mfa_recovery_code`, `auth_challenge` (`0014`) | Authenticated human; `user_session` | `TRUST_VAULT_MASTER_KEY` (dev) / HKDF | Yes | `FULLY IMPLEMENTED` |
| **WebAuthn / Passkeys** | Challenge generation, PEM key registration & assertion verify | `SecuritySettingsPage` (list & delete only; **no register/login UI**) | `POST /auth/webauthn/{register,authenticate}/{options,verify}`, `DELETE .../credentials/{id}` | `user_webauthn_credential`, `auth_challenge` (`0014`) | Authenticated human | None | API-only for register/auth | `PARTIALLY IMPLEMENTED` |
| **Step-Up Auth & Session Revocation** | 300s step-up window; list/revoke active sessions | `SecuritySettingsPage` (`/security`), `vault/api.ts` | `POST /auth/step-up`, `GET/DELETE /auth/sessions*` | `auth_session` (`0002`, `0014`) | Authenticated human | None | Yes | `FULLY IMPLEMENTED` |
| **Device Registration & Remote Revocation** | Registers device & revokes linked sessions | **No UI in `apps/web`** (used by Flutter app) | `POST/GET /auth/devices*`, `DELETE /auth/devices/{id}` (`identity/devices.py`) | `user_device` (`0018`) | Authenticated; RLS `tenant_isolation` | None | Yes via Flutter/CLI | `PARTIALLY IMPLEMENTED` |

### 3.5 Vendors & Vendor Risk Management
| Feature | What It Does | Frontend | Backend Endpoint & Service | DB Model & Migration | Permissions & RLS | External / Config Dep. | E2E Usable? | Status |
|---|---|---|---|---|---|---|---|---|
| **Vendor Directory, Lifecycle & 4-Eyes** | Create, onboard, checklist, review, approve, suspend, offboard | `VendorsPage` (`/vendors`), `VendorDetailPage` (`/vendors/:id`) | `GET /vendors/dashboard`, `GET/POST /vendors`, `GET/PUT /vendors/{id}`, `POST /vendors/{id}/onboarding/{action}`, `POST /vendors/{id}/offboard` | `vendor`, `checklist_item` (`0003`, `0020`) | `vendor.{read,manage,verify,approve,submit}`; RLS | None | Risk of `0020` check-constraint name mismatch in Postgres | `PARTIALLY IMPLEMENTED` |
| **Vendor Search & Duplicate Detection** | Filtered search & normalized duplicate detection | **No UI** | `GET /vendors/search`, `GET /vendors/duplicates` (`vendors/enterprise.py`) | `vendor` (`0003`, `0020`) | `vendor.read`; RLS | None | API-only | `PARTIALLY IMPLEMENTED` |
| **Bulk CSV Import & Export** | Dry-run/commit CSV import and CSV export | `VendorsPage` (`BulkVendorImport`) | `POST /vendors/import`, `GET /vendors/export` | `vendor` (`0003`, `0020`) | `vendor.manage`, `vendor.read`; RLS | None | Yes | `FULLY IMPLEMENTED` |
| **Vendor Contacts, Invite & Documents** | Manage contacts, invite external vendor, upload/scan/download docs | `VendorDetailPage` (no contact delete UI, no doc download button) | `GET/POST/DELETE .../contacts*`, `POST .../invite`, `POST/GET .../documents*` | `vendor_contact`, `vendor_document` (`0003`) | `vendor.{manage,document.upload,read}`; RLS | S3/MinIO or local storage | Partial | `PARTIALLY IMPLEMENTED` |
| **Configurable Risk Engine & Acceptance** | Weighted inherent/residual scoring, risk matrix, risk acceptance | `VendorDetailPage` (run buttons only; no `risk-config` or `risk-accept` UI) | `POST .../risk-assessment`, `POST .../enterprise-risk`, `POST .../risk-accept`, `GET/PUT /vendors/risk-config` | `risk_assessment`, `vendor_risk_config` (`0003`, `0020`) | `vendor.{verify,approve,manage}`; RLS | None | Partial | `PARTIALLY IMPLEMENTED` |
| **Due Diligence, Remediations, Incidents & Linked Contracts** | Assessments, remediation tasks, incidents, linked contracts, timeline | `VendorDetailPage` (`VendorEnterprisePanels`) | `.../assessments*`, `.../remediations*`, `.../incidents`, `.../contracts`, `.../timeline` | `vendor_due_diligence_assessment`, `vendor_remediation_task`, `vendor_incident` (`0020`) | `vendor.{read,verify,manage}`; RLS | None | Partial (UI omits several fields/states) | `PARTIALLY IMPLEMENTED` |
| **Vendor Rule-Based AI Suggestions** | Extracts `tax_id`/`expires_on` via regex heuristics | `VendorDetailPage` | `GET /vendors/{id}/ai-suggestions`, `POST /ai-suggestions/{id}/review` | `ai_suggestion` (`0003`) | `vendor.verify` / `ai.result.review`; RLS | Heuristic only (non-LLM) | Yes (heuristic) | `MOCKED` |

### 3.6 Contracts & Rooman Sign
| Feature | What It Does | Frontend | Backend Endpoint & Service | DB Model & Migration | Permissions & RLS | External / Config Dep. | E2E Usable? | Status |
|---|---|---|---|---|---|---|---|---|
| **Contract Repository, Lifecycle & Analytics** | CRUD, lifecycle transitions, calendar, analytics, CSV/JSON reports | `ContractsPage` (`/contracts`), `ContractDetailPage` (`/contracts/:id`) | `GET /contracts/{dashboard,eligible-vendors,calendar,analytics,reports/.../export}`, `GET/POST/PUT /contracts*`, `POST .../actions/{action}`, `extend`, `letters/{kind}` | `contract`, `vendor_eligibility_cache`, `contract_notification*` (`0004`, `0009`) | `contract.{read,create,edit,submit,approve,terminate}`; RLS | Worker for periodic sweeps | Yes | `FULLY IMPLEMENTED` |
| **Rich Authoring, Autosave & Collaborators** | WYSIWYG editor, autosave, DOCX import, PDF/DOCX export, collaborators | `ContractDetailPage`, `ContractDetailEnterpriseSection`, `RichContractEditor` | `PUT .../autosave`, `POST .../versions/{no}/restore`, `POST .../import-docx`, `GET .../export`, `GET/POST .../collaborators`, `PUT .../custom-fields` | `contract_version`, `contract_party`, `contract_collaborator` (`0004`, `0009`) | `contract.{edit,read}`; RLS | None | **Broken** (`showCollabForm` crash in UI; `initialText=""`) | `PARTIALLY IMPLEMENTED` |
| **Templates & Clause Library** | Manage/publish/seed templates and reusable clauses | `ContractTemplatesPage` (`/contracts/templates`; no preview UI) | `GET/POST /contract-templates*`, `GET/POST /clause-library*` | `contract_template`, `clause_library_item` (`0004`) | `contract.{read,create,edit}`; RLS | None | Yes | `PARTIALLY IMPLEMENTED` |
| **Versions, Redlines, Comments & WS Collab** | Version compare, redlines, comments, real-time WebSocket | `ContractDetailPage` (no comment Resolve button) | `.../versions*`, `.../redlines*`, `.../comments*`, `WS /contracts/{id}/collab` | `contract_comment`, `contract_redline` (`0004`, `0009`) | `contract.{read,edit}`; RLS | Single-process in-memory WS | Partial | `PARTIALLY IMPLEMENTED` |
| **Multi-Stage Approvals & Delegation** | Sequential/parallel approvals with threshold & delegation | `ContractDetailPage` (no delegation UI) | `POST /contracts/{id}/approve`, `POST .../approvals/{stage_no}/delegate` | `contract_approval` (`0004`) | `contract.approve`; RLS | None | Yes (approve); delegation API-only | `PARTIALLY IMPLEMENTED` |
| **Negotiation Rounds** | Track external/internal negotiation rounds | `ContractDetailPage` (hidden when 0 rounds) | `GET/POST .../negotiation-rounds`, `POST .../close` | `contract_negotiation_round` (`models.py:381`) | `contract.{read,edit}` | **Missing migration** | **Broken** (table missing in DB) | `SCAFFOLDED` |
| **Obligations & Reminders** | Track contract obligations, reminders, evidence | `ContractDetailPage` (no evidence UI) | `GET/POST/PUT .../obligations*`, `remind`, `evidence` | `contract_obligation` (`0004`) | `contract.{read,edit}`; RLS | Worker sweep | Partial | `PARTIALLY IMPLEMENTED` |
| **External Share Links** | Tokenized external review, comments & redlines | `ExternalSharePage` (`/shared-contract/:token`), `ContractDetailPage` | `GET/POST .../share-links`, `revoke`, `POST /contract-shares/{token}/*` | `contract_share_link` (`0009`) | Public token + optional passcode | None | Yes | `FULLY IMPLEMENTED` |
| **Contract Retention Purge** | Legal-hold-aware purge with dry-run preview | `ContractsEnterprisePanels` (dry-run preview only) | `POST /contracts/retention/purge` | `contract` (`0004`) + `legal_hold` (`0008`) | `contract.terminate` (human); RLS | None | Preview only in UI | `PARTIALLY IMPLEMENTED` |
| **Contract Rule-Based AI Helpers** | Missing-clause detection, clause recs, simplification | `ContractDetailPage` (labeled advisory non-LLM) | `GET .../ai-suggestions`, `POST .../ai-suggestions/{id}/review`, `.../ai/recommend-clauses`, `.../ai/simplify` | `contract_ai_suggestion` (`0004`) | `contract.read`, `ai.result.review`; RLS | Heuristic only (non-LLM) | Yes (heuristic) | `MOCKED` |
| **Rooman Sign (Internal SES)** | Envelopes, OTP email verify, typed/drawn signature, hash-chained audit, signed PDF | `SignPortalPage` (`/sign/:token`), `ContractDetailPage` | `/api/v1/sign/{envelopes*,sessions/{token}*}`, `POST /contracts/{id}/send-for-signature` | `sign_envelope`, `sign_signer`, `sign_field`, `sign_audit_event`, `signature_request` (`0004`, `0010`) | `contract.send_for_signature`, signer token + OTP; RLS | `TRUST_SIGNATURE_PROVIDER=rooman_sign` + Mailer | Yes (when configured) | `FULLY IMPLEMENTED` |
| **Sandbox & External HTTP E-Sign Adapters** | Simulated signing events; external HTTP webhook adapter | `ContractDetailPage` (Sandbox buttons always shown) | `POST .../signature-sandbox-event`, `POST /contracts/signature-webhooks/{provider}` | `signature_request` (`0004`) | `contract.send_for_signature` / HMAC | `execution.py:46` hardcodes `SandboxSignatureAdapter` | Sandbox mocked; HTTP webhook unwired | `MOCKED` |

### 3.7 Forms (Builder, Submissions, Analytics, Payments, Approvals, Webhooks, Offline)
| Feature | What It Does | Frontend | Backend Endpoint & Service | DB Model & Migration | Permissions & RLS | External / Config Dep. | E2E Usable? | Status |
|---|---|---|---|---|---|---|---|---|
| **Form Builder, Versioning & 22 Field Types** | Draft/publish/archive/clone, 22 field types, D&D within section, JSON condition AST, formulas | `FormsPage`, `FormBuilderPage`, `conditions.ts` | `POST/GET /forms`, `GET/PATCH /forms/{id}`, `PUT .../draft`, `POST .../versions`, `publish`, `archive`, `clone` | `form`, `form_version` (`0005`, `0011`) | `form.{build,read}`; RLS | None | Partial (UI omits some field constraints & custom themes) | `PARTIALLY IMPLEMENTED` |
| **AI Form Gen & PDF Extraction** | Generates draft schema from prompt (Ollama or deterministic) or PDF text | `FormsPage` | `POST /forms/ai/generate`, `POST /forms/ai/extract-document` (`forms/ai_gen.py`) | `form`, `form_version` (`0005`) | `form.build`; RLS | Optional Ollama; falls back to heuristic parser | Yes | `FULLY IMPLEMENTED` |
| **Dynamic Prefill & HMAC Tokens** | Resolves `user.*`, `vendor.*`, `contract.*` or signed prefill token | `PublicFormPage` (doesn't forward `?prefill=` query param) | `GET /forms/{id}/prefill`, `POST /forms/{id}/prefill-token` (`forms/prefill.py`) | `form` (`0005`) | `form.{read,submit,build}`; RLS | `TRUST_PREFILL_HMAC_SECRET` | Partial | `PARTIALLY IMPLEMENTED` |
| **Multi-Page, i18n & RTL** | Splits `page_break` steps, RTL `dir`, translated titles | `PublicFormPage` (ignores field-level translations; `FormSubmitPage` ignores `page_break`) | `GET /public/forms/{token}` (`forms/enterprise.py`) | `form` (`0011`) | Public token / `form.submit` | None | Partial | `PARTIALLY IMPLEMENTED` |
| **Public Links, Anonymous Submit & Embed/QR** | Tokenized public forms, availability windows, max submissions, embed snippets, QR SVG | `PublicFormPage` (`/f/:token`), `FormBuilderPage` | `POST/DELETE /forms/{id}/public-link`, `GET/POST /public/forms/{token}*` | `form`, `form_submission` (`0005`, `0011`) | Public token; RLS | `X-Frame-Options: DENY` blocks iframe embed; QR SVG is decorative hash, not ISO QR | Partial | `PARTIALLY IMPLEMENTED` |
| **Authenticated Submissions, Kanban & Attachments** | Draft, submit, Kanban drag-and-drop, quarantine/scan/download attachments | `FormSubmitPage`, `SubmissionsPage`, `SubmissionDetailPage`, `AttachmentPanel` | `.../submissions*`, `.../kanban`, `.../assign`, `.../attachments*` | `form_submission`, `form_submission_history`, `form_attachment` (`0005`, `0011`) | `form.{submit,read,review}`; RLS + append-only history | MinIO/S3; `SignatureScanner` (not ClamAV) | Yes | `FULLY IMPLEMENTED` |
| **Timers & Quizzes** | Server-enforced submission timers, quiz auto-grading, pass thresholds, attempt limits | `PublicFormPage` (countdown badge & score; no auto-submit, no builder UI) | `GET /forms/{id}/quiz-attempts`, `quizzes.py`, `submissions.py` | `form_quiz_attempt` (`0013`) | `form.{submit,read}`; RLS | None | Partial | `PARTIALLY IMPLEMENTED` |
| **Vault-Backed Sensitive Field Encryption & Exports** | AES-256-GCM encryption for `sensitive: true` answers; CSV & PDF exports; retention purge | `SubmissionsPage` (CSV), `SubmissionDetailPage` (PDF), `FormAnalyticsPage` (Purge) | `GET /form-submissions/export.csv`, `GET .../export.pdf`, `POST /forms/retention/assess-purge` | `form_submission` (`0012`) + `legal_hold` (`0008`) | `form.{read,build}`; RLS | Vault KMS / `TRUST_VAULT_MASTER_KEY` | Partial (PDF export doesn't decrypt sensitive fields) | `PARTIALLY IMPLEMENTED` |
| **Forms Analytics & Scheduled Reports** | Submission counts, averages, saved reports | `FormAnalyticsPage` (`/forms/analytics`; no `schedule_cron` UI) | `GET /forms-analytics`, `POST/GET /form-reports`, `POST .../run` | `form_report`, `form_view_event` (`0012`) | `form.read`; RLS | Worker sweep missing for `FormReport`; `record_public_view_event` unwired | Partial | `PARTIALLY IMPLEMENTED` |
| **Forms Payments & Order Forms** | Order creation, checkout, webhooks, reconciliation | **No UI** (`api.ts` unused) | `POST/GET /forms/{id}/orders`, `.../checkout`, `.../reconcile`, `POST /payment-webhooks/{provider}` | `form_payment_order`, `form_payment_event` (`0013`) | `form.{submit,read,review}`; RLS | `mock_local` mocked; `stripe`/`razorpay` lack live SDK/HTTP checkout | `mock_local` API works; live gateways unimplemented | `MOCKED` |
| **Forms Multi-Level Approvals & Comments** | Sequential approval stages, comments, stage delegation | `SubmissionDetailPage` (no delegation UI, no builder stage UI) | `POST .../review`, `POST .../approvals/{stage_no}/delegate`, `GET/POST .../comments` | `form_approval_stage`, `form_submission_comment` (`0011`) | `form.review` (human 4-eyes; `required_role` not enforced); RLS | None | Partial | `PARTIALLY IMPLEMENTED` |
| **Forms Webhooks & Branded Portal** | Per-form HMAC webhooks; custom domain portal config | `FormPortalIntegrationsPage` (`/forms/portal` — portal config only; per-form webhooks unused) | `.../webhooks*`, `GET/PUT /forms-portal`, `verify-domain`, `GET /public/portal/{slug}` | `form_webhook*`, `form_portal_config` (`0011`, `0013`) | `form.{build,read}`; RLS | `nslookup` DNS check; no public `/portal/:slug` route | Partial | `PARTIALLY IMPLEMENTED` |
| **Forms Offline Capabilities** | `localStorage` draft autosave & offline queue dedup | `PublicFormPage`, `offline.ts` | `client_submission_id` dedup in `submissions.py` | `form_submission` (`0013`) | Public token | No Service Worker/IndexedDB schema cache; no auto-sync on reconnect; attachments require online | Partial | `PARTIALLY IMPLEMENTED` |

### 3.8 Vault, Password Management, Sharing/JIT, Enterprise Identity, Audit/SIEM & Clients
| Feature | What It Does | Frontend | Backend Endpoint & Service | DB Model & Migration | Permissions & RLS | External / Config Dep. | E2E Usable? | Status |
|---|---|---|---|---|---|---|---|---|
| **Vault Secrets CRUD & AES-256-GCM + Transit KMS** | Encrypted secret storage with per-item DEK, AAD binding, HashiCorp Vault Transit KMS | `VaultPage`, `VaultItemDetailPage` | `POST/GET /vault/items`, `GET/PATCH /vault/items/{id}`, `rotate`, `archive` | `vault_item` (`0006`) | `vault.item.*` (internal only; `tenant_admin` cannot reveal); RLS | Vault Transit HTTPS/token in prod; `TRUST_VAULT_MASTER_KEY` in dev | Yes | `FULLY IMPLEMENTED` |
| **Grants, 4-Eyes, JIT Reveal & Break-Glass** | Time-boxed access requests/grants, 4-eyes approval, step-up + justification reveal, 30s remask | `VaultItemDetailPage`, `MembersPage` | `.../access-requests`, `.../grants*`, `POST .../reveal`, `GET .../access-log`, `POST /platform/.../vault-recovery-grant` | `vault_grant`, `vault_access_log` (`0006`) | `vault.item.{request_access,grant,reveal}`; RLS + append-only log | None | Yes | `FULLY IMPLEMENTED` |
| **Password Generator, Health, Breach Check, Policies & History** | Policy-compliant generator, strength/age/reuse/breach checks, version history & restore | `VaultHealthPage`, `VaultItemDetailPage` | `POST /vault/{generate,assess}-password`, `.../policies*`, `GET /vault/health`, `POST /vault/reminders`, `.../versions*` | `vault_password_policy`, `vault_item_version`, `vault_rotation_job` (`0015`) | `vault.item.*`; RLS | Optional HIBP k-anonymity API (off by default in UI) | Partial (`VaultHealthPage` has `item_id`, `/4`, `disallow_reuse` bugs) | `PARTIALLY IMPLEMENTED` |
| **Automated Credential Rotation Adapters** | `rooman_api_key`, `http_webhook`, `aws_iam`, `linux_ssh`, `active_directory` | `VaultItemDetailPage` (`rooman_api_key` & `http_webhook` only) | `POST /vault/items/{id}/auto-rotate` (`vault/credentials.py`) | `vault_rotation_job`, `vault_item_version` (`0015`) | `vault.item.rotate`; RLS | AWS creds, SSH `known_hosts` (missing in `AutoRotateIn`), `ldap3` (undeclared) + bind creds | `rooman_api_key`/`http_webhook` Yes; others broken/partial | `PARTIALLY IMPLEMENTED` |
| **SCIM 2.0 Provisioning** | SCIM Users, Groups, Bulk, filtering, hashed/rotatable SCIM tokens | `EnterpriseIdentityPage` (`/enterprise-identity`) | `/api/v1/scim/v2/*`, `/api/v1/enterprise-identity/scim-tokens*`, `provisioned-users` | `scim_token`, `scim_user_mapping` (`0016`) | SCIM token / `user.manage`; RLS | None | Yes | `FULLY IMPLEMENTED` |
| **LDAP / AD Directory Sync** | Configurable directory sync & run history | `EnterpriseIdentityPage` | `/api/v1/enterprise-identity/directories*` (`enterprise_identity/directory.py`) | `directory_connection`, `directory_sync_run` (`0016`) | `user.manage`; RLS | `ldap3` undeclared in `pyproject.toml`; no worker schedule; no group member extraction | Unconfigured / partial | `UNCONFIGURED` |
| **Vault Groups & Access Policies** | Create groups, assign roles, share items | `EnterpriseIdentityPage` (no member/share UI) | `/api/v1/enterprise-identity/groups*` (`groups.py`) | `vault_group`, `vault_group_member`, `vault_group_item_share` (`0016`) | `vault.item.grant`, `role.assign`; RLS | `vault/service.py` & `auth.py` don't enforce group shares/roles at read time | Partial | `PARTIALLY IMPLEMENTED` |
| **Security Audit, Hash-Chain, Exports, Mail Alerts & SIEM** | Tamper-evident `SecurityEvent`, CSV/PDF/JSON/CEF exports, Rooman Mail alerts, HMAC SIEM webhooks | `SecurityDashboardPage` (`/security-dashboard`) | `/api/v1/security-audit/*` (`security_audit/`) | `security_event`, `security_alert_preference`, `security_notification_delivery`, `security_audit_export`, `siem_*` (`0017`) | `audit.{read,export}`, `tenant.admin`, `integration.manage`; RLS | SMTP for alerts; HTTPS endpoint for SIEM; UI export link 401 bug | Yes (except export download link & SIEM worker retry) | `FULLY IMPLEMENTED` |
| **Vault Browser Extension (MV3)** | Popup, options, login form detection, user-confirmed autofill & password capture, generator | `apps/browser-extension/` | Calls `/api/v1/auth/*` & `/api/v1/vault/*` | Volatile memory + `chrome.storage.session` | Live backend JWT + step-up | Chrome/Edge >=120; no `host_permissions`; Open Vault URL bug (`:8000`) | Yes (dev/CORS) | `FULLY IMPLEMENTED` |
| **Vault Flutter Mobile & Desktop App** | Multi-platform Vault client w/ biometrics, secure storage, devices, audit | `apps/vault_app/` (Android, iOS, Win, macOS, Linux) | Calls `/api/v1/auth/*`, `/api/v1/vault/*`, `/api/v1/security-audit/events` | `flutter_secure_storage` + opt-in encrypted cache | Live backend JWT + step-up | Android SDK / Xcode / VS ATL / `libsecret`; macOS release missing network entitlement | Partial (needs native build hosts) | `PARTIALLY IMPLEMENTED` |
| **Vault CLI & Python/TS SDKs** | `rooman-vault` CLI, `rooman-vault-sdk` (Python), `@rooman-trust/vault-sdk` (TS) | `packages/{cli,sdk-python,sdk-ts}/` | Calls `/api/v1/{auth,vault,security-audit,integrations}/*` | `~/.rooman-vault-session` (CLI) | Bearer JWT / `X-API-Key` | Python 3.12+ / Node 24+; CLI lacks `step-up`/`rotate`; TS SDK subset | Yes | `FULLY IMPLEMENTED` |

### 3.9 Trust AI, Privacy & Compliance, Documents, Workflow, Integrations, Audit, Admin & Infra
| Feature | What It Does | Frontend | Backend Endpoint & Service | DB Model & Migration | Permissions & RLS | External / Config Dep. | E2E Usable? | Status |
|---|---|---|---|---|---|---|---|---|
| **Trust AI Job Execution & Worker** | Queues AI jobs, routes private/cloud, tracks quota/usage | `AiOverviewPage` (`/ai-review` — no job creation UI) | `POST/GET /api/v1/ai/jobs*`, `GET /api/v1/ai/usage` (`trust_ai/gateway.py`) | `ai_job`, `prompt_template`, `ai_usage_ledger` (`0007`) | `ai.job.{create,read}`; RLS | **No worker calls `execute_job()`**; **0 `prompt_template` seeded** | **Broken E2E** (jobs stay `queued` forever) | `PARTIALLY IMPLEMENTED` |
| **Trust AI Review Queue & Apply** | Human review & apply of AI findings to Vendors/Contracts/Forms | `AiReviewQueuePage`, `AiResultDetailPage` | `GET /ai/review-queue`, `GET/POST /ai/results/{id}*` (`api/ai_wiring.py`) | `ai_result`, `ai_review` (`0007`) | `ai.result.review`; RLS | Blocked upstream by job execution | Blocked upstream | `PARTIALLY IMPLEMENTED` |
| **Ollama Local Provider & Private Runtime** | HTTP `/api/chat` inference + SSRF check; deterministic dev fallback | `AiSettingsPage` (`/ai-review/settings`) | `trust_ai/providers.py` (`OllamaProvider`, `PrivateRuntimeProvider`) | `tenant.ai_routing_policy` (`0007`) | `tenant.admin` | `TRUST_AI_OLLAMA_BASE_URL` / `TRUST_AI_PRIVATE_RUNTIME_URL` | Ready for Ollama (if worker wired) | `UNCONFIGURED` |
| **Approved Cloud / Anthropic Provider** | Cloud AI provider abstraction | `AiSettingsPage` (`cloud_allowed` toggle) | `ApprovedCloudProvider` (`providers.py:421`) | `ai_usage_ledger` (`0007`) | `tenant.admin` | Hardcoded `https://api.cloud.invalid`; no live Anthropic/OpenAI HTTP | Mock/transport-only | `MOCKED` |
| **Privacy: DSARs, Legal Holds, RoPA, Controls & Evidence** | Full DSAR lifecycle, legal holds, RoPA, controls, evidence scan/verify | `/compliance*` (7 pages) | `/api/v1/privacy/{requests,legal-holds,processing-records,controls,evidence}*` | 7 tables (`0008`) | `privacy.*`; RLS | MinIO/S3; `SignatureScanner` | Yes | `FULLY IMPLEMENTED` |
| **Privacy: Retention Rules & Dry-Run Assessments** | Versioned retention rules & dry-run deletion assessment | `RetentionPage` (`/compliance/retention`) | `/api/v1/privacy/{retention-rules,deletion-assessments}*` | `retention_rule`, `deletion_assessment` (`0008`) | `privacy.retention.manage`; RLS | `owner_adapters={}` in router (assessments stop at `awaiting_owner_consumer`) | Partial (dry-run only) | `PARTIALLY IMPLEMENTED` |
| **Document Management (Extraction & FTS)** | PDF/text extraction, chunking, `tsvector` search | **No UI** (`apps/web/src/modules/documents/` missing) | No router. `documents/{service,extractor,access,events}.py` | `document_extraction`, `document_chunk` (`0007`) | Port-mediated; RLS | Image OCR disabled; `extract_and_index_document` never called; event prefix bug | **No** (unwired) | `SCAFFOLDED` |
| **Workflow Engine** | Cross-module workflow engine | **No UI** | `modules/workflow/__init__.py` placeholder only | None | `workflow.task.complete` unused | None | No | `MISSING` |
| **Platform Integrations & Scoped API** | API keys, HMAC webhooks, scoped Forms & Vault sync REST APIs | `FormPortalIntegrationsPage` (Forms only) | `/api/v1/integrations/*` (`api/integrations_router.py`) | `platform_api_key`, `platform_integration_webhook`, `platform_webhook_delivery` (`0013`) | `form.{build,read}` / `X-API-Key`; RLS | No worker retry for webhook deliveries | Partial | `PARTIALLY IMPLEMENTED` |
| **Notifications & Rooman Mail** | SMTP/file/log mailer + alert delivery retries | `SecurityDashboardPage` (alerts) | `identity/mailer.py`, `security_audit/alerts.py` | `security_notification_delivery` (`0017`) | `tenant.admin` | `TRUST_MAILER_BACKEND=smtp` + SMTP server in prod | Yes (with SMTP) | `FULLY IMPLEMENTED` |
| **Audit Logs (`/audit` & `audit_event`)** | Tenant audit stream | `/audit` renders **`ModulePlaceholder`** | `GET /api/v1/audit-events` (`platform/audit/`) | `audit_event`, `platform_audit_event` (`0001`, `0002`) | `audit.read`; RLS | Dashboard shows last 10 events | API-only (`/audit` placeholder) | `PARTIALLY IMPLEMENTED` |
| **Platform Administration & `/settings`** | Suspend/reactivate tenants, assign `vault_revealer` / `compliance_officer` | `/settings` renders **`ModulePlaceholder`**; no `/admin` page (only `vault_revealer` in `MembersPage`) | `/api/v1/platform/*` (`platform/administration/router.py`) | `tenant`, `membership_role` (`0001`, `0002`) | `is_platform_admin` | None | API-only (mostly) | `PARTIALLY IMPLEMENTED` |
| **Terraform Provider & K8s Sync Controller** | TF CRUD for policy/group/SIEM/API key; K8s `RoomanVaultSecret` CRD | `integrations/{terraform-provider-rooman-vault,kubernetes}/` | Calls `/vault/policies`, `/enterprise-identity/groups`, `/security-audit/siem`, `/integrations/*` | N/A | Bearer JWT / `X-API-Key` | Go 1.22+ / TF CLI; K8s lacks daemon loop, concrete `K8sSecretWriter`, & Dockerfile | TF: Yes; K8s: Scaffolded | `PARTIALLY IMPLEMENTED` |
| **Monitoring, Vault HCL & Docker Compose** | Prometheus, Alertmanager, Grafana, Vault HCL/policies, Nginx prod | `infrastructure/{monitoring,vault,docker}/`, `docker-compose.yml` | `/metrics`, `/health/{live,ready}` | N/A | Non-exposure in prod compose | `worker:9100`, `vault`, `ollama` targets down by default; Grafana unprovisioned; prod compose `mailer=log` | Partial | `PARTIALLY IMPLEMENTED` |

---

## 4. Frontend Route Inventory (`apps/web/src/app/App.tsx` & `Shell.tsx`)

### Public Routes
| Route | Page Component | Key Controls & States | Notes / Gaps |
|---|---|---|---|
| `/login` | `LoginPage` | Email/password form, TOTP/recovery MFA challenge step, error alert | No WebAuthn login button, no OIDC/SSO button |
| `/register` | `RegisterPage` | Org name, display name, email, password, 202 confirmation state | Email verification link targets missing `/verify-email` route |
| `/accept-invitation` | `AcceptInvitationPage` | Token query param, display name, password | No OIDC `id_token` support |
| `/forgot-password` | `ForgotPasswordPage` | Email input, enumeration-safe confirmation | Works with mailer |
| `/reset-password` | `ResetPasswordPage` | Token query param, new password | Works |
| `/shared-contract/:token` | `ExternalSharePage` | Optional passcode, contract view, comments, redlines | Functional E2E |
| `/sign/:token` | `SignPortalPage` | Document preview, OTP request/verify, typed/drawn signature canvas, SES consent, decline, signed PDF | Does not render/submit custom `SignField` inputs (`text`/`date`/`initials`) |
| `/f/:token` | `PublicFormPage` | Multi-page steps, RTL/i18n titles, countdown badge, quiz score, `localStorage` draft & offline queue | Does not forward `?prefill=` param; no auto-submit on timer expiry; no offline auto-sync |

### Authenticated Routes (inside `Shell.tsx` — responsive mobile drawer verified in `Shell.test.tsx`)
| Route | Page Component | Permission Gate (`Shell.tsx` / Page) | Available Actions & States | Disconnected / Placeholder Controls |
|---|---|---|---|---|
| `/` | `DashboardPage` | Authenticated | Cross-module KPIs, quick actions, pending approvals, deadlines, security alerts, global search, 3D `GovernanceSceneCanvas` | "Full audit log" links to `/audit` (`ModulePlaceholder`) |
| `/team` | `MembersPage` | `user.read` | Members list, invite, single-role assign, suspend/reactivate, revoke invite, custom role create/delete, Platform Admin `vault_revealer` modal | Single-role dropdown only; custom role assign fails in backend; no edit custom role UI |
| `/vendors` | `VendorsPage` | `vendor.read` | KPI cards, vendor table, Create Vendor, Bulk CSV Import/Export | No search/filter/pagination UI (`GET /vendors/search`, `/duplicates` unused) |
| `/vendors/:id` | `VendorDetailPage` | `vendor.read` | Checklist verify, upload doc, invite vendor, lifecycle transitions, risk run, contacts, assessments, remediations, incidents, contracts, timeline | Edit only updates `tax_id`; no doc download, no checklist reject/waive, no contact delete, no `risk-config`/`risk-accept` UI |
| `/contracts` | `ContractsPage` | `contract.read` | KPIs, search/filter, create contract, calendar, analytics, CSV/JSON export, notifications, retention purge preview | Purge hardcoded `dry_run: true`; notification prefs limited |
| `/contracts/templates` | `ContractTemplatesPage` | `contract.read` | Templates & clauses list, create, seed predefined, publish/archive | No template preview button (`POST .../preview`) |
| `/contracts/:id` | `ContractDetailPage` | `contract.read` | Lifecycle, approvals, versions/compare/upload/download, DOCX import/export, obligations, redlines, comments, share links, Sandbox/Rooman Sign, AI helpers | **`showCollabForm` ReferenceError crash**; `initialText=""` in editor; negotiation rounds hidden when 0; Sandbox buttons always visible; no comment resolve / delegate / obligation evidence UI |
| `/forms` | `FormsPage` | `form.{read,submit,build,review}` | List/filter forms, create form, clone, AI generate from prompt, extract from PDF | Functional |
| `/forms/analytics` | `FormAnalyticsPage` | `form.read` | Analytics KPIs, saved reports preview, retention dry-run/purge | No `schedule_cron` or email delivery UI |
| `/forms/portal` | `FormPortalIntegrationsPage` | `form.{build,read}` | Branded portal slug/domain/verify, API keys CRUD, webhooks create/list (Forms-scoped) | No webhook delivery logs/retry UI; no per-form webhooks UI; no `/portal/:slug` route |
| `/forms/:id` | `FormBuilderPage` | `form.build` | 22 field types, drag-and-drop reorder within section, `ConditionEditor`, publish/version/archive, public link/QR/embed | No UI for timers, quizzes, `i18n`, `custom_theme`, `approval_stages`, `prefill_mapping`, or `formula_expr` |
| `/forms/:id/submit` | `FormSubmitPage` | `form.submit` | Draft/submit basic fields, upload attachments | Ignores `page_break`, timers, offline drafts, and special field widgets |
| `/form-submissions` | `SubmissionsPage` | `form.{read,submit,review}` | Table + Kanban drag-and-drop, filters, CSV export | Functional |
| `/form-submissions/:id` | `SubmissionDetailPage` | `form.{read,submit,review}` | Review accept/reject, assign, comments, PDF export, attachments | No delegation UI; PDF export doesn't decrypt sensitive fields |
| `/vault` | `VaultPage` | `vault.item.*` | Metadata-only list, filter, create item, link to Health/Security | No `policy_id` selector on create |
| `/vault/health` | `VaultHealthPage` | `vault.item.read_meta` | Health score, findings, password generator, custom password policies | Bugs: `f.item_id` (`undefined`), `score/4` (out of 100), `disallow_reuse` (vs `forbid_reuse`), no delete policy UI |
| `/vault/:id` | `VaultItemDetailPage` | `vault.item.*` | Metadata edit, rotate, auto-rotate (`rooman_api_key`/`http_webhook`), archive, grants/4-eyes, step-up reveal (30s mask), version history/restore, access log | `aws_iam`, `linux_ssh`, `active_directory` missing from auto-rotate dropdown |
| `/security` | `SecuritySettingsPage` | Authenticated | Profile update, change password, TOTP enroll/verify/disable, WebAuthn list/delete, active sessions revoke | No WebAuthn key registration UI |
| `/security-dashboard` | `SecurityDashboardPage` | `audit.read` | Security KPIs, hash-chain verify, events filter, CSV/PDF/JSON/CEF exports, Mail alert prefs/retry, SIEM subscriptions/retry | Export `<a href>` download fails with `401` (missing Bearer header) |
| `/enterprise-identity` | `EnterpriseIdentityPage` | `user.read` | SCIM tokens CRUD/rotate, provisioned users, directory connections/sync/runs, Vault groups create/delete | Broken `<Link to="/members">` (404); no group member/item-share UI |
| `/ai-review` | `AiOverviewPage` | `ai.*` / `tenant.admin` | Quota usage, jobs list/filter, cancel queued jobs | No "Create AI Job" form/button (`createAiJob` unused) |
| `/ai-review/queue` | `AiReviewQueuePage` | `ai.result.review` | Filter/paginate review queue | Blocked upstream by missing AI worker/seeds |
| `/ai-review/results/:resultId` | `AiResultDetailPage` | `ai.result.review` | Findings/citations, Accept/Edit/Reject + Apply | Functional when result exists |
| `/ai-review/settings` | `AiSettingsPage` | `tenant.admin` | `ai_routing_policy` (`private_only`/`cloud_allowed`) | Only tenant setting exposed in UI |
| `/compliance` | `ComplianceOverviewPage` | `privacy.*` | DSAR stats, filter, create DSAR | Functional |
| `/compliance/requests/:id` | `DsarDetailPage` | `privacy.*` | Verify identity, start, complete, reject, close, evidence | Functional |
| `/compliance/controls` | `ControlsPage` | `privacy.*` | Controls list, create, inline status update | Functional |
| `/compliance/controls/:id` | `ControlDetailPage` | `privacy.*` | Control detail, upload/verify evidence | No evidence download button |
| `/compliance/holds` | `LegalHoldsPage` | `privacy.*` | Place/release legal holds | Functional |
| `/compliance/retention` | `RetentionPage` | `privacy.*` | Retention rules CRUD/activate/retire, dry-run assessments | Assessments stop at `awaiting_owner_consumer` |
| `/compliance/inventory` | `InventoryPage` | `privacy.*` | RoPA list, create, activate/retire | No field edit UI after creation |
| `/audit` | **`ModulePlaceholder`** | Sidebar (`Shell.tsx`) | Placeholder text only ("not yet configured") | **Placeholder** despite `GET /api/v1/audit-events` & `/security-dashboard` |
| `/settings` | **`ModulePlaceholder`** | Sidebar (`Shell.tsx`) | Placeholder text only ("not yet configured") | **Placeholder** despite `/security` & `/tenants/current/settings` |
| `*` | `NotFoundPage` | Any | 404 fallback | Hits `/verify-email`, `/members`, `/portal/:slug` |

---

## 5. Backend API Inventory (`362` Route Decorators)

| Router Module (`backend/src/trust/`) | Prefix | Count | Endpoint Families |
|---|---|---|---|
| `api/health.py` | *(root)* | 4 | `GET /health/live`, `GET /health/ready`, `GET /api/v1/meta`, `GET /metrics` |
| `api/workspace/router.py` | `/api/v1/workspace` | 2 | `GET /dashboard`, `GET /search` |
| `api/integrations_router.py` | `/api/v1/integrations` | 12 | `POST/GET/DELETE /api-keys*`, `POST/GET /webhooks*`, `POST /webhook-deliveries/{id}/retry`, `GET /forms*`, `POST /forms/{id}/submissions`, `GET /vault/items`, `POST /vault/sync-secret` |
| `platform/identity/router.py` | *(explicit `/api/v1/auth/...`, `/.well-known/jwks.json`)* | 30 | Auth (`register`, `login`, `oidc/exchange`, `refresh`, `logout`, `switch-tenant`, `password-reset/*`, `verify-email`, `invitations/accept`, `change-password`, `me`), JWKS, MFA (`mfa/status`, `totp/*`, `webauthn/*`, `step-up`), `sessions*`, `devices*` |
| `platform/tenancy/router.py` | `/api/v1` | 13 | `tenants/current*`, `members*`, `invitations*`, `roles*`, `permissions` |
| `platform/administration/router.py` | `/api/v1/platform` | 7 | `GET /tenants`, `POST /tenants/{id}/{suspend,reactivate}`, `POST/DELETE .../members/{id}/{vault-revealer,compliance-officer}` |
| `platform/audit/router.py` | `/api/v1` | 1 | `GET /audit-events` |
| `platform/enterprise_identity/router.py` | `/api/v1/scim/v2`, `/api/v1/enterprise-identity` | 35 | SCIM 2.0 (`ServiceProviderConfig`, `Schemas`, `ResourceTypes`, `Users*`, `Groups*`, `Bulk` — 16 routes); Admin (`scim-tokens*`, `provisioned-users`, `directories*`, `groups*` — 19 routes) |
| `platform/security_audit/router.py` | `/api/v1/security-audit` | 16 | `dashboard`, `events*`, `exports*`, `alerts/*`, `siem/*` |
| `platform/sign/router.py` | `/api/v1/sign` | 11 | `envelopes*` (`POST/GET`, `cancel`, `verify`, `signed-pdf`, `evidence`), public `sessions/{token}*` (`GET`, `otp`, `otp/verify`, `submit`) |
| `modules/vendors/router.py` | `/api/v1` | 37 | `vendors/dashboard`, `vendors*`, `search`, `duplicates`, `import`, `export`, `risk-config`, `invite`, `gaps`, `documents*`, `checklist/{key}`, `onboarding/{action}`, `ai-suggestions*`, `risk-assessment`, `enterprise-risk`, `risk-accept`, `contacts*`, `offboard`, `timeline`, `assessments*`, `remediations*`, `contracts`, `incidents*` |
| `modules/contracts/router.py` | `/api/v1` | 69 | `contract-templates*`, `clause-library*`, `contracts*`, `versions*`, `documents*`, `clauses`, `comments*`, `approve`, `delegate`, `send-for-signature`, `signed-document`, `signature-sandbox-event`, `signature-webhooks/{provider}`, `signature-evidence`, `actions/{action}`, `obligations*`, `ai-suggestions*`, `autosave`, `import-docx`, `export`, `collaborators*`, `custom-fields`, `redlines*`, `activity`, `share-links*`, `contract-shares/{token}/*`, `extend`, `letters/{kind}`, `ai/*`, `witness-attest`, **`WEBSOCKET /contracts/{id}/collab`** |
| `modules/forms/router.py` | `/api/v1` | 56 | `forms*`, `form-submissions*`, `form-attachments*`, `public/forms/{token}*`, `forms-analytics`, `form-reports*`, `forms/retention/assess-purge`, `forms/ai/*`, `orders*`, `form-orders*`, `payment-webhooks/{provider}`, `prefill*`, `quiz-attempts`, `forms-portal*`, `public/portal/{slug}` |
| `modules/vault/router.py` | `/api/v1` | 27 | `vault/items*`, `rotate`, `archive`, `reveal`, `access-log`, `access-requests`, `grants*`, `vault-recovery-grant`, `generate-password`, `assess-password`, `policies*`, `health`, `reminders`, `versions*`, `auto-rotate`, `autofill-audit` |
| `modules/trust_ai/router.py` | `/api/v1/ai` | 8 | `POST/GET /jobs*`, `POST /jobs/{id}/cancel`, `GET /usage`, `GET /review-queue`, `GET/POST /results/{id}*` |
| `modules/privacy_compliance/router.py` | `/api/v1/privacy` | 34 | `processing-records*`, `retention-rules*`, `legal-holds*`, `deletion-assessments*`, `controls*`, `evidence*`, `requests*` |

---

## 6. Database, Migrations, Workers & Shared Services Inventory

### 6.1 Alembic Migration Chain (`0001`–`0020`, Single Head `0020`)
- `0001`: Initial platform (`tenant`, `outbox_event`, `inbox_processed`, `audit_event` + RLS)
- `0002`: Identity, tenancy & RBAC (`app_user`, `external_identity`, `auth_session`, `membership`, `invitation`, `role`, `permission`, `role_permission`, `membership_role`, `password_reset_token`, `email_verification_token`, `platform_audit_event`)
- `0003`: Vendor onboarding (`vendor`, `vendor_contact`, `vendor_document`, `checklist_item`, `ai_suggestion`, `risk_assessment` + RLS)
- `0004`: Contracts (`vendor_eligibility_cache`, `contract_template`, `clause_library_item`, `contract`, `contract_version`, `contract_party`, `contract_clause`, `contract_comment`, `contract_approval`, `signature_request`, `contract_obligation`, `contract_ai_suggestion` + RLS)
- `0005`: Forms (`form`, `form_version`, `form_submission`, `form_submission_history`, `form_attachment`, `form_ai_suggestion` + RLS)
- `0006`: Vault (`vault_item`, `vault_grant`, `vault_access_log` + RLS + append-only log trigger)
- `0007`: Trust AI & Documents (`prompt_template`, `ai_job`, `ai_result`, `ai_review`, `ai_quota_counter`, `ai_usage_ledger`, `document_extraction`, `document_chunk` + RLS + immutable prompt trigger)
- `0008`: Privacy & Compliance (`retention_rule`, `processing_record`, `legal_hold`, `legal_hold_event`, `privacy_request`, `privacy_request_event`, `deletion_assessment`, `compliance_control`, `evidence_item` + RLS)
- `0009`: Contracts Enterprise (`contract_redline`, `contract_share_link`, `contract_collaborator`, `contract_notification`, `contract_notification_preference` + RLS)
- `0010`: Rooman Sign (`sign_envelope`, `sign_signer`, `sign_field`, `sign_audit_event` + RLS + append-only trigger)
- `0011`: Forms Enterprise (`form_approval_stage`, `form_submission_comment`, `form_webhook`, `form_webhook_delivery`, `form_notification_log` + RLS)
- `0012`: Forms Analytics, Privacy & Vault AI (`form_report`, `form_view_event` + RLS)
- `0013`: Forms Slice 3 & Integrations (`form_payment_order`, `form_payment_event`, `form_quiz_attempt`, `form_portal_config`, `platform_api_key`, `platform_integration_webhook`, `platform_webhook_delivery` + RLS)
- `0014`: Vault Slice 1 MFA (`user_mfa_totp`, `user_mfa_recovery_code`, `user_webauthn_credential`, `auth_challenge`)
- `0015`: Vault Slice 2 Credentials (`vault_password_policy`, `vault_item_version`, `vault_rotation_job` + RLS)
- `0016`: Vault Slice 3 Enterprise Identity (`scim_token`, `scim_user_mapping`, `vault_group`, `vault_group_member`, `vault_group_item_share`, `directory_connection`, `directory_sync_run` + RLS)
- `0017`: Vault Slice 4 Audit & SIEM (`security_event`, `security_alert_preference`, `security_notification_delivery`, `security_audit_export`, `siem_subscription`, `siem_delivery` + RLS)
- `0018`: Vault Slice 6 Devices (`user_device` + RLS)
- `0019`: IAM Slice 1 Custom Roles (`role` & `role_permission` RLS policies + `trust_app` grants)
- `0020`: Vendors Slice 3 Enterprise Risk (`vendor_risk_config`, `vendor_due_diligence_assessment`, `vendor_remediation_task`, `vendor_incident` + RLS)
- **Schema Gap:** `ContractNegotiationRound` (`contract_negotiation_round` in `contracts/models.py:381`) has **no migration**, and `0020` drops `ck_vendor_ck_vendor_status` / `ck_vendor_ck_vendor_risk_tier` instead of `0003`'s `ck_vendor_status` / `ck_vendor_risk_tier`.

### 6.2 Background Workers, Queues & Shared Services
- **Total ORM Tables:** `108` (`contracts`: 17 + 1 unmigrated `contract_negotiation_round`; `documents`: 2; `forms`: 16; `privacy_compliance`: 9; `trust_ai`: 6; `vault`: 6; `vendors`: 10; `platform/*`: 39; `shared/outbox`: 2).
- **RabbitMQ Topology (`trust/workers/runner.py`):** Exchange `trust.events` (topic), DLX `trust.dlx`, quorum queues `trust.bootstrap`, `trust.contracts` (`vendor.onboarding.#`), `trust.forms` (`form.#`, `vendor.onboarding.#`).
- **Worker Periodic Sweeps (60s):** `run_periodic_contract_sweeps` (renewals/expirations/obligations) and `run_periodic_security_sweeps` (scheduled `SecurityAuditExport` runs + `SecurityNotificationDelivery` retries).
- **Missing Worker Coverage:** `trust_ai` (`execute_job`), `FormReport` scheduled runs, `SiemDelivery` retries, `PlatformWebhookDelivery` retries, `DirectoryConnection` scheduled syncs, `sign.envelope.*` queue consumer, and `documents` invalidation queue consumer.
- **Shared Services (`trust/shared/`):** `db.py` (RLS `tenant_session`), `outbox.py`, `storage.py` (S3/MinIO/local), `files.py` (sniffing + EICAR/PDF signature scanner), `http_security.py` (SSRF/DNS pinning), `vault_crypto.py` + `kms_transit.py`, `qr.py`, `legal_holds.py`, `ai_ports.py`, `privacy_ports.py`, `settings.py`, `logging.py`.
- **Duplicate / Overlapping Implementations:**
  - Two webhook delivery frameworks (`FormWebhook`/`FormWebhookDelivery` in `forms/` vs `PlatformIntegrationWebhook`/`PlatformWebhookDelivery` in `platform/integrations/`).
  - Two audit trails (`audit_event` with unused `prev_hash`/`hash` columns vs `security_event` with active SHA-256 hash chain).
  - Rule-based heuristic `AiSuggestion` in `vendors/analysis.py` and `contracts/analysis.py` operating independently from `trust_ai/gateway.py`.

---

## 7. User Workflow Inventory

| Workflow | Flow Summary | Status & Incomplete/Broken Transitions |
|---|---|---|
| **Register, Login, MFA & Sessions** | `/register` -> `/login` -> TOTP challenge -> `DashboardPage` -> `/security` (profile, password change, TOTP, revoke sessions) | Works E2E. Broken: `/verify-email` link 404s; no WebAuthn register/login UI; no OIDC/tenant-switch UI. |
| **Tenants, Members & Roles** | `/team` -> invite user -> `/accept-invitation` -> assign role / suspend / create custom role | Built-in roles work E2E. **Broken**: assigning any custom role (`0019`) fails in `_system_roles()`. |
| **Vendors & Risk Management** | `/vendors` -> create/import -> `/vendors/:id` upload docs, checklist, submit/approve -> risk assessment -> assessments/remediations/incidents -> offboard | Core flow works; `0020` constraint-name mismatch can block newer statuses; UI omits doc download, checklist reject/waive, risk-config, risk-accept. |
| **Contracts & Signing** | `/contracts` -> create from vendor/template -> edit/approve/share -> `send-for-signature` -> `/sign/:token` (OTP + draw/type sign) -> `executed` | **Broken**: `ContractDetailPage` crashes on `showCollabForm`; `contract_negotiation_round` table missing; `SandboxSignatureAdapter` hardcoded unless `rooman_sign` configured. |
| **Forms Build, Publish & Submit** | `/forms` -> `/forms/:id` build & publish -> `/f/:token` submit (multi-page, timer, quiz, offline draft) -> `/form-submissions` Kanban/review -> CSV/PDF export | Works for core forms; offline queue has no auto-sync; PDF export doesn't decrypt Vault-encrypted fields; scheduled reports don't run automatically. |
| **Payments & Reconciliation** | `POST /forms/{id}/orders` -> `checkout` -> webhook -> `reconcile` | **Broken E2E**: No UI; `mock_local` works in dev API only; Stripe/Razorpay checkout/reconcile unimplemented. |
| **Vault Secrets, Reveal & Rotation** | `/vault` -> create item -> grant/4-eyes -> step-up + justification reveal -> `/vault/health` -> rotate -> `/security-dashboard` | Core CRUD/grants/reveal work E2E. `VaultHealthPage` has field/score bugs; SSH/AD/AWS rotation incomplete; export download link 401s. |
| **Trust AI & Documents** | Submit AI job -> worker executes -> `/ai-review/queue` -> review & apply | **Broken E2E**: No job-create UI, no worker calling `execute_job()`, 0 seeded `prompt_template` rows, `documents` extractor never called. |
| **Privacy & Compliance** | `/compliance` DSARs, `/compliance/holds`, `/compliance/retention`, `/compliance/inventory`, `/compliance/controls` | DSARs, Holds, RoPA, Controls/Evidence work E2E. Retention assessments stop at `awaiting_owner_consumer` (no owner adapters wired). |

---

## 8. Integrations & External Dependencies

| Integration | Status | Mock vs Live | Required Config / Dependencies | Usable Now? & What Remains |
|---|---|---|---|---|
| **Rooman SMTP** | `FULLY IMPLEMENTED` | Real `smtplib` (`SmtpMailer`) + `file`/`log` dev | `TRUST_MAILER_BACKEND=smtp`, `TRUST_SMTP_HOST/PORT/USER/PASSWORD/FROM` | Usable with live SMTP; `docker-compose.prod.yml` currently sets `log`. |
| **Ollama (Local AI)** | `UNCONFIGURED` | Real `httpx` (`/api/chat`, `/api/tags`); deterministic fallback | `TRUST_AI_OLLAMA_BASE_URL`, `TRUST_AI_OLLAMA_MODEL` | Works in `forms/ai_gen.py`; `trust_ai` jobs blocked by missing worker & prompt templates. |
| **Anthropic / Cloud AI** | `MOCKED` | Transport-only (`https://api.cloud.invalid`) | Live provider URL, API key, HTTP adapter | Not usable without implementing live Anthropic/OpenAI adapter. |
| **HashiCorp Vault Transit** | `FULLY IMPLEMENTED` | Real `httpx` Transit API; `EnvVaultKeyProvider` in dev | `TRUST_VAULT_KMS_PROVIDER=hashicorp_transit`, `TRUST_VAULT_TRANSIT_{ADDR,TOKEN,CA_CERT}`, `TRUST_VAULT_KMS_KEY_ID` | Usable against live Vault; `docker-compose.prod.yml` omits `TRUST_VAULT_TRANSIT_*` env pass-through. |
| **LDAP / LDAPS** | `UNCONFIGURED` | Raw TLS handshake fallback if `ldap3` absent | `ldap3` package (missing from `pyproject.toml`), LDAPS host, bind DN/creds | Cannot sync real AD/LDAP without `ldap3`, bind creds, and group member extraction. |
| **SCIM 2.0** | `FULLY IMPLEMENTED` | Live REST `/api/v1/scim/v2/*` | Scoped SCIM token | Usable immediately; in-memory rate limiter is per-process. |
| **AWS IAM** | `PARTIALLY IMPLEMENTED` | Real `boto3.client("iam").create_access_key` | Ambient AWS IAM creds | Missing UI option and old-key cleanup (hits 2-key AWS limit). |
| **Kubernetes** | `SCAFFOLDED` | CRD YAML + `sync_once` client | K8s cluster, `K8sSecretWriter` impl, controller loop, Dockerfile | Not runnable as a pod yet. |
| **Payment Gateways** | `MOCKED` / `UNCONFIGURED` | `MockLocalPaymentAdapter` (dev); Stripe/Razorpay stubs | Live Stripe/Razorpay SDK/HTTP checkout & webhook verification | Only `mock_local` works via API in dev. |
| **Electronic Signatures** | `PARTIALLY IMPLEMENTED` | **Rooman Sign** live; **Sandbox** mocked; **HTTP Webhook** unwired | `TRUST_SIGNATURE_PROVIDER=rooman_sign` | Rooman Sign works; external commercial HTTP adapter unreachable. |
| **MinIO / S3** | `FULLY IMPLEMENTED` | Real `boto3` S3 or local FS | `TRUST_S3_ENDPOINT_URL`, keys, quarantine/released buckets | Usable locally via Compose (`minio:latest` unpinned). |
| **Monitoring & Alerting** | `PARTIALLY IMPLEMENTED` | Live API `/metrics` & `postgres-exporter` | Live SMTP for Alertmanager; Grafana dashboards; worker/vault/ollama targets | Grafana unprovisioned; `worker:9100`, `vault`, `ollama` scrape targets fail by default. |
| **Browser Extension (MV3)** | `FULLY IMPLEMENTED` | Live API (`fetch`), mocked in tests | Chrome/Edge >=120, CORS / `host_permissions` | Usable; fix "Open Vault" `:8000` -> `:5173` URL & `host_permissions`. |
| **Flutter Mobile & Desktop** | `PARTIALLY IMPLEMENTED` | Live API (`http`), OS secure storage | Android SDK/keystore, Xcode/Apple signing, VS ATL, Linux `libsecret` | Compiles/runs where SDKs exist; macOS release needs `network.client` entitlement. |

---

## 9. Incomplete, Missing, Mocked, Duplicate & Broken Items

1. **Missing Features:** `modules/workflow` engine; `apps/web` `/audit` & `/settings` & `/admin` & `/verify-email` pages; `modules/documents` HTTP router & UI; Forms payment checkout UI; Trust AI job submission UI & worker consumer; seeded `prompt_template` rows; Kubernetes concrete `K8sSecretWriter`, reconcile loop, and Dockerfile; Grafana provisioned dashboards; Forms `custom_theme` / `approval_stages` / `quiz` / `timer` builder UI.
2. **Broken Workflows & Bugs:**
   - `ContractDetailPage.tsx:786,789,802` `showCollabForm` `ReferenceError` crash.
   - `ContractNegotiationRound` (`contract_negotiation_round`) missing Alembic migration.
   - `tenancy/service.py` `_system_roles()` blocks assigning custom RBAC roles (`0019`).
   - Migration `0020` drops wrong constraint names (`ck_vendor_ck_vendor_*` instead of `ck_vendor_*`).
   - `VaultHealthPage.tsx` `f.item_id` (`undefined`), `score/4`, and `disallow_reuse` mismatches.
   - `SecurityDashboardPage.tsx` `<a href>` export download -> `401`.
   - `EnterpriseIdentityPage.tsx` `<Link to="/members">` -> `404`.
   - `PopupApp.tsx` "Open Vault" opens `:8000` instead of `:5173`.
   - `workspace/service.py` counts `PlatformWebhookDelivery.status == 'failed'` instead of `'retrying'`.
   - `documents/events.py` `type_prefix="document."` mismatches `vendor.*`/`form.*` invalidation types.
3. **Mocked / Heuristic-Only:** `SandboxSignatureAdapter`; `ApprovedCloudProvider`; `MockLocalPaymentAdapter`; `vendors/analysis.py` & `contracts/analysis.py` rule-based AI; `shared/qr.py` SHA-256 visual QR matrix; `shared/files.py` `SignatureScanner` (non-AV); `forms/ai_gen.py` deterministic fallback.
4. **Duplicate Functionality:** Dual webhook engines (`FormWebhook` vs `PlatformIntegrationWebhook`); dual audit tables (`audit_event` unused hash columns vs `security_event` hash chain); dual AI suggestion paths (`vendors`/`contracts` local heuristics vs `trust_ai` gateway).

---

## 10. Security-Sensitive Features Requiring Special Testing
- **Tenant Isolation & PostgreSQL RLS:** Cross-tenant access across all 108 tables (especially `0019` `role`/`role_permission` write policies and `0020` vendor tables).
- **Vault Four-Eyes, Step-Up & Reveal:** `tenant_admin` exclusion from `vault.item.reveal`, 300s step-up expiry, session/device revocation invalidating cached tokens, Break-Glass `<=4h` recovery grant.
- **Public Token & Unauthenticated Surfaces:** `/public/forms/{token}`, `/shared-contract/{token}`, `/sign/{token}` (OTP brute-force 5-attempt lock, single-use token replay), `/api/v1/scim/v2/*` token hashing & privilege-escalation prevention, `X-API-Key` workload secret sync scope tags.
- **SSRF & DNS Rebinding:** `trust.shared.http_security.resolve_and_pin_webhook_target` across Forms webhooks, Platform webhooks, SIEM webhooks, and `http_webhook_adapter` rotation.
- **CSP / Framing / Injection:** `embed_allowed_origins` vs `X-Frame-Options: DENY`, CSV formula injection neutralization (`export.csv`), ReDoS-safe regex validation in Forms, `SignatureScanner` quarantine bypass tests.
- **Cryptography & Secret Redaction:** AES-256-GCM AAD tampering (`v1|{tenant_id}|{item_id}|{enc_version}`), Vault Transit fail-closed behavior in `TRUST_ENV=production`, log/notification/audit redaction, and browser extension `chrome.storage.session`-only token storage.

---

## 11. External Infrastructure Dependencies
1. **PostgreSQL 18 (`pgvector`)** with non-owner `trust_app` runtime role + `trust_owner` migration role.
2. **RabbitMQ 4** (AMQP + management/prometheus plugins).
3. **MinIO / S3** (quarantine & released buckets).
4. **HashiCorp Vault (Transit Engine + TLS certs)** (`TRUST_VAULT_TRANSIT_*` + `rooman-trust-app.hcl`).
5. **Rooman SMTP Relay** (`TRUST_MAILER_BACKEND=smtp`, `TRUST_SMTP_*`).
6. **Ollama Local Inference Server** (`TRUST_AI_OLLAMA_BASE_URL`, model pulled).
7. **Live LDAP / Active Directory Server** (`ldaps://`, `ldap3` package, service bind account).
8. **External Payment Gateway (Stripe / Razorpay)** & **Licensed Commercial eSign Provider** (if required beyond Rooman Sign).
9. **AWS IAM / Linux SSH Targets / Kubernetes Cluster** (for automated rotation & K8s secret sync).
10. **Native Build Hosts** (Android SDK + release keystore, macOS + Xcode + Apple certs, Windows VS C++/ATL, Linux `libsecret`/GTK3, Chrome Web Store).

---

## 12. Overall Implementation Summary

| Module | Total Features | Fully Implemented | Partial | Scaffolded | Mocked | Unconfigured | Missing | Not Verified |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Authentication & Identity | 6 | 4 | 2 | 0 | 0 | 0 | 0 | 0 |
| Tenant, Team & Roles/Permissions | 5 | 2 | 3 | 0 | 0 | 0 | 0 | 0 |
| Dashboard & Workspace | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 |
| MFA, Step-Up & Security Settings | 4 | 2 | 2 | 0 | 0 | 0 | 0 | 0 |
| Vendors & Vendor Risk Management | 7 | 1 | 5 | 0 | 1 | 0 | 0 | 0 |
| Contracts & Rooman Sign | 11 | 3 | 5 | 1 | 2 | 0 | 0 | 0 |
| Forms (Builder, Submissions, Analytics, Payments, Approvals, Webhooks, Offline) | 13 | 2 | 10 | 0 | 1 | 0 | 0 | 0 |
| Vault (Core, Passwords, Rotation, Grants, SCIM/LDAP/Groups, Audit/SIEM, Clients) | 11 | 5 | 5 | 0 | 0 | 1 | 0 | 0 |
| Trust AI | 4 | 1 | 1 | 0 | 1 | 1 | 0 | 0 |
| Privacy & Compliance | 2 | 1 | 1 | 0 | 0 | 0 | 0 | 0 |
| Document Management | 1 | 0 | 0 | 1 | 0 | 0 | 0 | 0 |
| Workflow | 1 | 0 | 0 | 0 | 0 | 0 | 1 | 0 |
| Platform Integrations, Notifications, Audit & Admin | 4 | 1 | 3 | 0 | 0 | 0 | 0 | 0 |
| Infrastructure (Terraform, K8s, Monitoring, Vault HCL, Compose) | 2 | 0 | 2 | 0 | 0 | 0 | 0 | 0 |
| **TOTAL** | **73** | **24** | **39** | **2** | **5** | **2** | **1** | **0** |

### Overall Capability Breakdown (73 Inspected Feature Records)
- **Implemented capabilities (`Fully Implemented` + `Partial`):** **63 / 73 (86.3%)** — `24` Fully Implemented + `39` Partially Implemented.
- **End-to-end usable capabilities right now (with local/dev infra):** **24 / 73** fully implemented end-to-end (plus core paths of most partial features, excluding the confirmed broken transitions in Section 9).
- **Capabilities awaiting configuration / external infra:** **2** directly classified `Unconfigured` (`Ollama`, `LDAP/LDAPS`), plus live production configuration dependencies (`HashiCorp Vault Transit`, `Rooman SMTP`, `AWS IAM`, `Kubernetes`, `Stripe/Razorpay`, native mobile/desktop signing).
- **Capabilities awaiting testing (not executed in this read-only audit):** **All 73** feature records require structured functional, security, and live-infra verification in the upcoming testing phase (especially the security-sensitive surfaces in Section 10 and the 10 confirmed bugs in Section 9).
