# Rooman Trust — Frontend Redesign Audit (`FRONTEND-REDESIGN-AUDIT.md`)

**Date:** 2026-12-05  
**Repository:** `srujanrooman/rooman-trust-platform`  
**Branch:** `feat/frontend-redesign` (from `feat/step-16-forms` @ `9ecb66a`)  
**Status:** Read-only inspection complete; zero source code modified.

---

## 1. Baseline Validation Metrics (`apps/web`)

| Check | Command | Baseline Result |
| --- | --- | --- |
| TypeScript | `npm run typecheck` (`tsc -b --noEmit`) | Passed (`0` errors) |
| ESLint | `npm run lint` (`eslint .`) | Passed (`0` errors) |
| Prettier | `npm run format:check` | Passed (`0` warnings) |
| Vitest Unit Tests | `npm test` (`vitest run`) | Passed (`7` files, `48/48` tests) |
| Production Build | `npm run build` (`tsc -b && vite build`) | Passed (`126` modules) |
| Playwright E2E Inventory | `e2e/*.spec.ts` | `8` spec files, `11` `test(...)` blocks |

---

## 2. Frontend Architecture & Shared Services Inventory

- **Entry & Routing:** `src/main.tsx`, `src/app/App.tsx` (React Router v7 `createBrowserRouter`, React Query v5 `QueryClientProvider`, `AuthProvider`, `ErrorBoundary`).
- **Application Shell:** `src/components/Shell.tsx` (`w-full bg-slate-900 text-white md:w-56`, `NAV_ITEMS` permission gating).
- **API & Auth Services:**
  - `src/services/api.ts`: In-memory `accessToken`, `httpOnly` refresh cookie, single-flight `refreshSession()`, `apiFetch` (auto-sets `Content-Type: application/json` only when `body !== undefined && !(body instanceof FormData)`), `postJson`, RFC 9457 `ApiError`, `getMeta()`.
  - `src/services/auth.tsx`: `AuthProvider`, `useAuth()` (`state`, `can(permission)`, `login`, `acceptInvitation`, `logout`).
- **Styling:** `src/index.css` (Tailwind CSS v4 `@import 'tailwindcss'`, placeholder `@theme` tokens `--color-brand: #1d4ed8`, `--color-surface: #f8fafc`, `--color-ink: #0f172a`, `system-ui, sans-serif`).
- **Error Boundary:** `src/shared/ErrorBoundary.tsx`.

---

## 3. Module-by-Module Audit

### 3.1 Authentication & Login (`src/modules/identity/pages.tsx`)
- **Routes:** `/login`, `/register`, `/accept-invitation`, `/forgot-password`, `/reset-password`.
- **Features & APIs:** Sign-in (`useAuth().login`), organization registration (`POST /api/v1/auth/register`), invitation acceptance (`useAuth().acceptInvitation`), password reset request (`POST /api/v1/auth/password-reset/request`), reset confirmation (`POST /api/v1/auth/password-reset/confirm`).
- **UI & Preservation:** Simple centered `Card` (`max-w-sm`), `Field` inputs, `role="alert"` error text. Must preserve all labels/button names (`Email`, `Password`, `Sign in`, `Organization name`, `Your name`, `Work email`, `Create organization`, `Accept invitation`).
- **Redesign Improvements:** Add Rooman light-surface `BrandLogo`, token-aligned card elevation, field-level focus states, and mobile outer padding.

### 3.2 Main Dashboard & Placeholders (`src/modules/pages.tsx`)
- **Routes:** `/` (`DashboardPage`), `/audit` (`ModulePlaceholder`), `/settings` (`ModulePlaceholder`), `*` (`NotFoundPage`).
- **Features & APIs:** `DashboardPage` queries `getMeta()` (`['meta']`) for service, version, and environment. `/audit` and `/settings` are visible to all authenticated users in `NAV_ITEMS` with no permission gate.
- **Redesign Improvements:** Replace raw bordered box with Rooman Trust `Card` + `Badge` connectivity status (`tabular-nums`, zero fabricated KPIs); add structured placeholder cards for `/audit` and `/settings`.

### 3.3 Identity, Team & Tenant Interfaces (`src/modules/identity/MembersPage.tsx`)
- **Routes:** `/team` (`permission: 'user.read'`).
- **APIs:** `GET /api/v1/members`, `GET /api/v1/invitations`, `GET /api/v1/roles` (`can('role.read')`), `POST /api/v1/invitations` (`can('user.invite')`), `PUT /api/v1/members/:id/roles` (`can('role.assign')`), `PUT /api/v1/members/:id/status` (`can('user.manage')`), `DELETE /api/v1/invitations/:id`, plus `assignVaultRevealer` / `revokeVaultRevealer` (`POST`/`DELETE /api/v1/platform/tenants/:tid/members/:mid/vault-revealer`).
- **Security & Permissions:** Tenant-scoped (`user.read`), **not** platform-admin-only; `vault_revealer` assignment/revocation is strictly gated by `is_platform_admin` and requires `Platform Admin justification (min 10 characters)`. *(Note: Compliance Officer provisioning/revocation is currently backend-only and not exposed in `MembersPage.tsx`.)*
- **Redesign Improvements:** Wrap Members & Invitations tables in `TableContainer`, convert `vault_revealer` justification panel to accessible `Modal`, and add status `Badge` pills.

### 3.4 Vendors (`src/modules/vendors/pages.tsx`)
- **Routes:** `/vendors` (`VendorsPage`), `/vendors/:id` (`VendorDetailPage`), nav `permission: 'vendor.read'`.
- **APIs:** `GET /api/v1/vendors`, `GET /api/v1/vendors/dashboard`, `POST /api/v1/vendors`, `GET /api/v1/vendors/:id`, `/documents`, `/gaps`, `/ai-suggestions`, `POST .../onboarding/:action`, `PUT /api/v1/vendors/:id`, `POST .../documents` (`FormData`), `PUT .../checklist/:key`, `POST /api/v1/ai-suggestions/:sid/review`, `POST .../risk-assessment`, `POST .../invite`.
- **Security & Preservation:** External vendor auto-redirects to their own `/vendors/:id` when `items.length === 1` and `!can('vendor.manage') && !can('vendor.verify')`. Preserves deterministic AI advisory notice (*"not a language model"*), risk assessment advisory note, and role-gated actions (`vendor.manage`, `vendor.verify`, `vendor.approve`, `vendor.document.upload`, `ai.job.read`, `ai.result.review`).
- **Redesign Improvements:** KPI summary strip from `/vendors/dashboard`, filterable `TableContainer`, structured detail header with status `Badge`, and clean tab/card separation for checklist, documents, gaps, and AI suggestions.

### 3.5 Contracts (`src/modules/contracts/pages.tsx`, `ContractDetailPage.tsx`, `ContractTemplatesPage.tsx`)
- **Routes:** `/contracts`, `/contracts/templates`, `/contracts/:id`, nav `permission: 'contract.read'`.
- **APIs:** `/api/v1/contracts` (list, search, status, dashboard, eligible-vendors), `/api/v1/contract-templates`, `/api/v1/clause-library`, contract actions, versions, document upload/download (`document_status === 'released'`), comments, obligations, AI suggestions, approvals, signature & sandbox events, execution evidence download.
- **Security & Preservation:** `isVendorSide` (`roles.includes('external_vendor')`) hides templates, dashboard, comments, obligations, AI suggestions, version compare, and internal actions. Amber `role="alert"` when `vendor_status_flag !== 'active'`.
- **Redesign Improvements:** Search/filter toolbar, `TableContainer`, lifecycle status stepper, clean split-section layout for versions, approvals, obligations, and signature evidence.

### 3.6 Forms & Submissions (`src/modules/forms/*.tsx`)
- **Routes:** `/forms`, `/forms/:id`, `/forms/:id/submit`, `/form-submissions`, `/form-submissions/:id`, nav `anyPermission: ['form.read', 'form.submit', 'form.build', 'form.review']`.
- **Features & Security:** Version-pinned submission (`form_version_id`, `immutable === true`), conditional AST fields (`conditions.ts`), `FormData` attachment upload (`AttachmentPanel.tsx`), AV scan gating (`released` vs `quarantined` retry), 4-eyes review guard (`submitter_id === currentUserId`), mandatory reason for `rejected`/`returned_for_changes`, inline `422` field error mapping.
- **Redesign Improvements:** Modernize builder cards, field condition editors, and submission inbox `TableContainer`; replace inline publish/archive confirmation with accessible `Modal` (preserving button text `Confirm Publish` / `Confirm Archive`).

### 3.7 Vault (`src/modules/vault/VaultPage.tsx`, `VaultItemDetailPage.tsx`)
- **Routes:** `/vault`, `/vault/:id`, nav `anyPermission: ['vault.item.read_meta', 'vault.item.create', 'vault.item.request_access', 'vault.item.grant', 'vault.item.reveal']`.
- **Security & Preservation:** Metadata-only list (`••••••••`), `type="password" autoComplete="off"` secret inputs cleared on submit/cancel, `revealVaultItem` uses `cache: 'no-store'` (never cached in React Query), `minLength={5}` justification, `30_000ms` auto-remask timer, stale async response guard (`attemptIdRef`, `mountedRef`, `revealOpenRef`), remask on close/logout/archive/unmount, and 4-eyes grant approval guard (`g.requested_by === currentUserId`).
- **Redesign Improvements:** Upgrade inline reveal dialog to accessible `Modal` with `aria-live` countdown indicator (`data-testid="revealed-secret-value"` preserved) and `TableContainer` for items/grants/access-log.

### 3.8 Trust AI (`src/modules/trust_ai/*.tsx`)
- **Routes:** `/ai-review`, `/ai-review/queue`, `/ai-review/results/:resultId`, `/ai-review/settings`, nav `anyPermission: ['ai.job.read', 'ai.job.create', 'ai.result.review', 'tenant.admin']`.
- **Security & Preservation:** Blocks `external_vendor` from Review Queue & Result Detail even if permission is present. Advisory-only banner on Overview, `ReviewPanel` hidden on stale/invalid/`not_required` results (`role="alert"` warning), `409` conflict handler invalidates and refreshes latest state, `tenant.admin`-gated routing policy (`private_only` | `cloud_allowed`) with `data-testid="current-routing-policy"`.
- **Redesign Improvements:** Polish `TrustAiLayout` sub-navigation tabs, quota `Card` (`tabular-nums`), filterable queue `TableContainer`, and split-pane finding vs. output inspection on `AiResultDetailPage`.

### 3.9 Privacy & Compliance (`src/modules/privacy_compliance/*.tsx`)
- **Routes:** `/compliance`, `/compliance/requests/:id`, `/compliance/controls`, `/compliance/controls/:id`, `/compliance/holds`, `/compliance/retention`, `/compliance/inventory`, nav `anyPermission: ['privacy.read', 'privacy.request.manage', 'privacy.hold.manage', 'privacy.retention.manage', 'privacy.inventory.manage', 'privacy.evidence.manage']`.
- **Security & Preservation:** Blocks `external_vendor`; persistent `role="note"` non-certification banner; `createDeletionAssessment` hardcodes `dry_run: true`; `10 MiB` upload cap + `scan_status === 'clean' && sha256` verification gate; Legal Hold scope validation; `window.confirm` guards (can be upgraded to accessible `Modal` while keeping test compatibility).
- **Redesign Improvements:** Tabbed `ComplianceLayout`, clean `TableContainer` lists with pagination, structured DSAR & Control detail cards, and clear dry-run warning `Alert`.

---

## 4. Playwright E2E Preservation Matrix (`e2e/*.spec.ts`)

| Spec File | Tests | Critical Selectors & Behaviors to Preserve |
| --- | ---: | --- |
| `e2e/shell.spec.ts` | `1` | `/` redirects anonymous visitor to `/Sign in to Rooman Trust/`; `nav[aria-label="Primary"]` count `0` |
| `e2e/identity.spec.ts` | `1` | Register, Login, Team cell check, reload session persistence (no JWT in storage), `Sign out` |
| `e2e/vendor-onboarding.spec.ts` | `1` | Create vendor, dev-mailbox invite, accept-invitation, vendor upload/submit, deterministic AI `Accept`, `Verify`, `Approve` |
| `e2e/vendor-to-contract.spec.ts` | `1` | Vendor onboarding + Templates, create contract, review/approve, send for signature, sandbox signature, download evidence |
| `e2e/forms.spec.ts` | `1` | Builder (`New Form`, `Save Draft`, `Publish` -> `Confirm Publish`), Vendor (`Fill Form`, `setInputFiles`, `Submit Form`), Reviewer (`Accept`, `Return for Changes`, `Reject`), authz/isolation, `375×812` overflow & `Tab` |
| `e2e/vault.spec.ts` | `1` | Masked list/detail, `Reveal Secret` + justification + `Confirm Reveal`, `data-testid="revealed-secret-value"`, `Mask Secret`, `375×812` overflow, `/team` `Assign/Revoke Vault Revealer` |
| `e2e/trust-ai.spec.ts` | `3` | Overview `4 / 500` & `Cancel`, Queue `Total matching: 1`, `Inspect` & `Submit review` -> `Apply status: applied`, Settings `data-testid="current-routing-policy"`, stale `role="alert"`, `409` conflict refresh |
| `e2e/privacy-compliance.spec.ts` | `2` | `Compliance` nav, `role="note"`, `Compliance sections` nav, DSAR lifecycle + evidence, Controls/Holds/Retention (`Run Dry-Run Assessment`)/Inventory, auditor & `external_vendor` role checks |

---

## 5. Summary of Existing Strengths & Weaknesses

- **Strengths:** Clean separation of API/auth (`services/`), consistent React Query usage, strong RBAC & security invariants (Vault `no-store`/30s timer, Trust AI `HUMAN_ONLY`/`409`, Privacy `dry_run: true`, 4-eyes guards), `48/48` passing Vitest tests, and `11` comprehensive E2E scenarios.
- **Weaknesses:** Placeholder Tailwind `@theme` tokens (`system-ui`, generic `#1d4ed8` blue), no Rooman logo or `Mona Sans` font, non-collapsible mobile nav (wrapped pills), no top utility bar or breadcrumbs, inconsistent inline forms/tables/banners, and raw `window.confirm` / ad-hoc dialogs lacking focus trapping.
