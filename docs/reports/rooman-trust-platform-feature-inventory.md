# Rooman Trust Platform — Repository-Wide Feature Inventory & Completion Tracker

**Updated:** 2026-12-12  
**Branch:** `main` (preserving baseline commit `7713b1a`)

## 1. Platform-Wide Module Inventory (10 Target Areas)

| # | Area | Existing Implementation | Identified Gaps | Status |
|---|---|---|---|---|
| 1 | **Identity & Access Management** | Auth, OIDC JWKS, TOTP/WebAuthn/Step-up, Sessions, Devices, SCIM 2.0, Directory Sync, Vault Groups, `MembersPage`, `SecuritySettingsPage`, `EnterpriseIdentityPage` | Authenticated change-password (`POST /api/v1/auth/change-password`), profile update (`PATCH /api/v1/auth/me`), custom tenant roles (`GET /permissions`, `POST/PUT/DELETE /roles`), `LoginPage` MFA challenge UI | **Implemented in Slice 1** |
| 2 | **Dashboard & Workspace** | `DashboardPage` (`apps/web/src/modules/pages.tsx`), Governance 3D scene | Cross-module live KPIs, quick actions, workspace search/activity feed | **Implemented in Slice 2** |
| 3 | **Vendors & Vendor Risk** | 15 backend endpoints (`vendors/router.py`), `VendorsPage`, `VendorDetailPage` | Automated risk scoring matrix, reassessment scheduling, offboarding workflow | **Implemented in Slice 3** |
| 4 | **Documents & Document Management** | Shared backend library (`documents/{models,service,extractor,access,events}.py`) | Standalone Document Library API (`/api/v1/documents*`) & frontend Documents UI | **Pending (Slice 4)** |
| 5 | **Integrations & Developer Platform** | `integrations/router.py` (API keys, webhooks, Forms/Vault scoped), CLI, Python/TS SDKs, Terraform, K8s | Unified Developer & Integrations Hub UI (`/integrations`) | **Pending (Slice 5)** |
| 6 | **Workflow & Automation** | Domain-specific approvals in Contracts/Forms; `modules/workflow/__init__.py` empty | Cross-module workflow rule engine & UI (`/workflows`) | **Pending (Slice 6)** |
| 7 | **Tenant, Org & Platform Admin** | `administration/router.py`, `tenancy/router.py` | Organization Settings & Platform Admin UI (`/admin`, `/settings`) | **Pending (Slice 7)** |
| 8 | **Notifications & Collaboration** | Rooman Mail (`SmtpMailer`), security alerts, Forms comments, Contracts Yjs | In-app notification center & unread/read API + bell UI | **Pending (Slice 8)** |
| 9 | **Cross-Platform Experience** | MV3 browser extension (`apps/browser-extension/`), Flutter app (`apps/vault_app/`) | Native Windows ATL / Android licenses / macOS & Linux hosts; extension E2E auth | **Partial (Host/Env Blocked for native builds)** |
| 10 | **Security, Performance & Ops** | RLS, KMS Transit, hash-chained `SecurityEvent`, Prometheus/Alertmanager, DR docs | Per-endpoint rate limiting & readiness checks across new modules | **Ongoing** |

## 2. Slice 1 (Identity & Access Management) Evidence
- **Backend:**
  - `backend/src/trust/platform/identity/service.py` & `router.py`: `change_password` (`POST /api/v1/auth/change-password`), `update_profile` (`PATCH /api/v1/auth/me`).
  - `backend/src/trust/platform/tenancy/service.py` & `router.py`: `list_permissions_catalogue` (`GET /api/v1/permissions`), `create_custom_role` (`POST /api/v1/roles`), `update_custom_role` (`PUT /api/v1/roles/{role_id}`), `delete_custom_role` (`DELETE /api/v1/roles/{role_id}`) with privilege-escalation & system-role protection.
- **Frontend:**
  - `apps/web/src/services/auth.tsx` & `apps/web/src/modules/identity/pages.tsx`: `LoginPage` MFA (`totp_code` / `recovery_code`) challenge flow.
  - `apps/web/src/modules/vault/SecuritySettingsPage.tsx`: Profile & Change Password card.
  - `apps/web/src/modules/identity/MembersPage.tsx`: Custom Roles & RBAC management card.
- **Tests:** `tests/integration/test_iam_slice1.py`, `tests/unit`, `tests/security`, `apps/web` Vitest & `npm run build`.

## 3. Slice 2 (Dashboard & Workspace) Evidence
- **Backend:**
  - `backend/src/trust/platform/workspace/service.py` & `router.py` (mounted in `backend/src/trust/api/app.py`):
    - `GET /api/v1/workspace/dashboard`: Single-session, RLS-enforced, permission-filtered aggregation across Contracts (total/active/pending approvals/expiring soon/overdue obligations/recent), Forms (total/published/submissions/pending approvals), Vault (active/due rotation/rotation failures/security alerts), Vendors (total/active/pending reviews/risk distribution), Documents (total/extracted/recent), Privacy & Compliance (open DSARs/unresolved findings/deadlines), Integrations (API keys/webhooks/failed deliveries), Pending Approvals, Upcoming Deadlines, and Activity Timeline.
    - `GET /api/v1/workspace/search`: Tenant-isolated, permission-checked, paginated search across Contracts, Forms, Submissions, Vendors, Documents, Vault metadata only (never secret values), and Team Members.
- **Frontend:**
  - `apps/web/src/modules/pages.tsx`: Upgraded `DashboardPage` with permission-aware Quick Actions, Global Workspace Search (category filter & pagination), cross-module KPIs, Vendor Risk `DonutChart`, Trust AI quota, Module Health chart, Pending Approvals, Upcoming Deadlines, Recent Contracts & Documents, and Recent Tenant Activity.
- **Tests:** `tests/integration/test_workspace_slice2.py`, `apps/web/src/modules/workspace_slice2.test.tsx`, Ruff, secret scan, `pytest tests/unit tests/security -q` (`171 passed`), `pytest tests/integration/test_workspace_slice2.py tests/integration/test_iam_slice1.py tests/integration/test_tenant_isolation.py -q` (`10 passed`), `apps/web` `npm run build` & Vitest (`19 passed`).

## 4. Slice 3 (Vendors & Vendor Risk Management) Evidence
- **Database & RLS:** `backend/migrations/versions/20261221_0020_vendors_enterprise_risk.py` (Migration `0020`): extended `vendor` (`entity_type`, `tags`, `owner_id`, `reassessment_interval_days`, `next_reassessment_on`, `offboarded_at`, `offboarded`/`terminated`/`critical` constraints) and `risk_assessment` (`likelihood`, `impact`, `inherent_score`, `residual_score`, `category_scores`, `accepted_by`, `accepted_at`, `acceptance_justification`), and added `vendor_risk_config`, `vendor_due_diligence_assessment`, `vendor_remediation_task`, and `vendor_incident` with `FORCE ROW LEVEL SECURITY`.
- **Backend:** `backend/src/trust/modules/vendors/enterprise.py` & `router.py`:
  - Search/filtering/pagination (`/api/v1/vendors/search`), duplicate detection (`/api/v1/vendors/duplicates`), bulk CSV import (`/api/v1/vendors/import`) & formula-safe CSV export (`/api/v1/vendors/export`).
  - Multiple contacts (`/contacts`), vendor offboarding (`/offboard`), relationship timeline (`/timeline`), linked contracts (`/contracts`), incidents (`/incidents`).
  - Due diligence assessments reusing Rooman Forms (`/assessments`, `/assessments/{id}/review` with versioning).
  - Configurable weighted risk engine (`/risk-config`, `/enterprise-risk` computing inherent & residual risk with remediation credit, `/risk-accept`, `/remediations`).
- **Frontend:** `apps/web/src/modules/vendors/pages.tsx`: CSV export & bulk import on `VendorsPage`; tabbed `VendorEnterprisePanels` on `VendorDetailPage` (Due Diligence, Risk Matrix & Remediations, Contracts, Incidents & Timeline, Contacts & Offboarding).
- **Tests:** `tests/integration/test_vendors_slice3.py`, `tests/integration/test_migrations.py`, `tests/integration/test_tenant_isolation.py` (`18 passed`), `pytest tests/unit tests/security -q` (`171 passed`), `apps/web` `npm run build` & Vitest (`5 passed`).
