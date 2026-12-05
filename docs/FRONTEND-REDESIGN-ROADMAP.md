# Rooman Trust — Frontend Redesign Roadmap (`FRONTEND-REDESIGN-ROADMAP.md`)

**Date:** 2026-12-05  
**Branch:** `feat/frontend-redesign`

Every phase below must pass `npm run typecheck`, `npm run lint`, `npm run format:check`, `npm test`, `npm run build`, and responsive Chromium checks (`1440×900`, `768×1024`, `390×844`) before the next phase is authorized. **Demo data is postponed until all redesign phases and regression tests are accepted.**

---

## Phase 1 — Foundation Tokens, Brand Assets & Fonts
- **Files:** `src/index.css`, `src/assets/brand/{logo-rooman-dark.webp,logo-rooman-light.svg}`, `src/assets/fonts/{mona-sans-latin.woff2,MONA-SANS-LICENSE.txt}`.
- **Acceptance:** `Mona Sans` loads locally under SIL OFL 1.1; all `@theme` tokens & WCAG AA contrast pairs verified; `0` module pages modified.

## Phase 2 — Responsive Application Shell & Shared UI Primitives
- **Dependencies:** Phase 1.
- **Files:** `src/components/{Shell.tsx,Shell.test.tsx}`, `src/shared/theme/{Alert,Badge,BrandLogo,Breadcrumbs,Button,Card,Input,Modal,Table,focusUtils,index,ThemePrimitives.test}.ts(x)`.
- **UI & Accessibility:** Persistent `#1A1C1E` sidebar (`md:`/`lg:`), collapsible `< md` mobile drawer (`inert` when closed, `role="dialog"`/`aria-modal="true"` when open, `Tab`/`Shift+Tab` trap, `Escape`/backdrop/nav-click close, exact `body.style.overflow` restore), sticky top bar with `Breadcrumbs` & user role badge, skip-to-content link.
- **Acceptance:** All existing + new drawer/modal unit & Chromium tests pass at `1440×900`, `768×1024`, and `390×844` with `0px` horizontal overflow.

## Phase 3A — Auth, Dashboard, Placeholders & Team (First Module Checkpoint)
- **Dependencies:** Phase 2 (+ add `Select` primitive to `src/shared/theme/`).
- **Files:** `src/modules/identity/pages.tsx`, `src/modules/identity/MembersPage.tsx`, `src/modules/pages.tsx`, `src/shared/theme/{Select.tsx,index.ts}`.
- **Preserved Functionality:** All `/login`, `/register`, `/accept-invitation`, `/forgot-password`, `/reset-password` flows; `DashboardPage` `getMeta()` connectivity check (no fabricated KPIs); `MembersPage` permissions (`user.read`, `user.invite`, `role.read`, `role.assign`, `user.manage`, `is_platform_admin` for `vault_revealer` with min-10-char justification).
- **Acceptance:** `App.test.tsx`, `ThemePrimitives.test.tsx`, `Shell.test.tsx`, `e2e/shell.spec.ts`, `e2e/identity.spec.ts` assertions preserved; Chromium screenshots at `1440×900`, `768×1024`, `390×844`.

## Phase 3B — Vendors & Contracts
- **Dependencies:** Phase 3A acceptance.
- **Files:** `src/modules/vendors/pages.tsx`, `src/modules/contracts/{pages.tsx,ContractDetailPage.tsx,ContractTemplatesPage.tsx}`.
- **Preserved Functionality:** External vendor auto-redirect & scoping, deterministic AI advisory notice, risk assessment, checklist verification, `FormData` document upload, released-document download, comments/obligations/approvals/signature sandbox flows.
- **Acceptance:** `vendors/pages.test.tsx`, `contracts/pages.test.tsx`, `e2e/vendor-onboarding.spec.ts`, `e2e/vendor-to-contract.spec.ts` assertions preserved.

## Phase 3C — Forms & Submissions
- **Dependencies:** Phase 3B acceptance.
- **Files:** `src/modules/forms/{FormsPage.tsx,FormBuilderPage.tsx,FormSubmitPage.tsx,SubmissionsPage.tsx,SubmissionDetailPage.tsx,AttachmentPanel.tsx}`.
- **Preserved Functionality:** Version-pinned immutable rendering, AST conditional logic, `FormData` upload (no manual `Content-Type`), AV `released`/`quarantined` gating, 4-eyes review guard, mandatory rejection/return reason, `422` field error mapping.
- **Acceptance:** `forms/pages.test.tsx` and `e2e/forms.spec.ts` assertions preserved.

## Phase 3D — Security-Sensitive Modules (3 Separate Acceptance Checkpoints)
- **Phase 3D-1: Vault** (`src/modules/vault/{VaultPage.tsx,VaultItemDetailPage.tsx}`)
  - Preserves masking, `cache: 'no-store'`, 30s auto-remask timer, stale-response guard, justification `minLength={5}`, 4-eyes grant approval, `data-testid="revealed-secret-value"`.
  - Acceptance: `vault/pages.test.tsx` + `e2e/vault.spec.ts`.
- **Phase 3D-2: Trust AI** (`src/modules/trust_ai/{TrustAiLayout.tsx,AiOverviewPage.tsx,AiReviewQueuePage.tsx,AiResultDetailPage.tsx,AiSettingsPage.tsx}`)
  - Preserves `external_vendor` block, `HUMAN_ONLY` review panel gating, stale/invalid read-only guards, `409` concurrent review refresh, `tenant.admin` routing policy (`data-testid="current-routing-policy"`).
  - Acceptance: `trust_ai/pages.test.tsx` + `e2e/trust-ai.spec.ts`.
- **Phase 3D-3: Privacy & Compliance** (`src/modules/privacy_compliance/{ComplianceLayout.tsx,ComplianceOverviewPage.tsx,DsarDetailPage.tsx,ControlsPage.tsx,ControlDetailPage.tsx,EvidenceSection.tsx,LegalHoldsPage.tsx,RetentionPage.tsx,InventoryPage.tsx}`)
  - Preserves `role="note"` non-certification banner, `dry_run: true` deletion assessment guard, `10 MiB` & `scan_status === 'clean'` evidence verification, legal hold scope validation, `external_vendor` block.
  - Acceptance: `privacy_compliance/pages.test.tsx` + `e2e/privacy-compliance.spec.ts`.

## Phase 4 — Final Cross-Module Regression & E2E Sign-Off
- Full Vitest + Playwright E2E (`11` tests) + responsive/WCAG AA audit across all routes. Only after Phase 4 passes will demo-data seeding be considered.
