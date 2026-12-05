# Rooman Trust — Frontend Redesign Decisions (`FRONTEND-REDESIGN-DECISIONS.md`)

**Date:** 2026-12-05  
**Branch:** `feat/frontend-redesign`

---

## 1. Confirmed Architectural & Design Decisions

| ID | Decision | Rationale |
| --- | --- | --- |
| **D-01** | **Use `rooman.com` as primary brand reference (not `rooman.net`)** | `rooman.com` reflects Rooman's current *"Staff. Train. Build. Transform."* AI-first enterprise positioning; `rooman.net` redirects to `rooman.com`. |
| **D-02** | **Bundle `Mona Sans` locally under SIL OFL 1.1** | Eliminates external CDN dependency and matches `rooman.com`'s verified variable font while preserving `MONA-SANS-LICENSE.txt`. |
| **D-03** | **Restrict `#508CCC` to non-text accents and `#1A1C1E`-on-`#508CCC` pills** | `#508CCC` on `#FFFFFF` is `3.52:1` (fails WCAG AA for normal text). Interactive links and focus rings on light surfaces use `#1D4ED8` (`6.70:1`). |
| **D-04** | **Treat `#FFFFFF` cards as an explicit SaaS adaptation** | `rooman.com` uses `#FAFAFA` sections and `#1A1C1E` feature cards; `#FFFFFF` cards over `#FAFAFA` are an enterprise UI adaptation for dense tables and forms. |
| **D-05** | **Use `npm` + `apps/web/package-lock.json` exclusively** | `Makefile` and `.github/workflows/*.yml` standardize on `npm ci`; introducing `pnpm-lock.yaml` is prohibited. |
| **D-06** | **Single-DOM `<nav>` with `inert` for mobile drawer** | Using one `<nav aria-label="Primary">` (setting `inert` when closed on `< 768px` and `role="dialog"`/`aria-modal="true"` when open) prevents duplicate-link failures in Vitest while guaranteeing keyboard & screen-reader isolation. |
| **D-07** | **Preserve exact `body.style.overflow` on scroll lock** | `useBodyScrollLock` records and restores the prior inline `overflow` string on close and unmount instead of resetting to `""`. |
| **D-08** | **Split Phase 3D into 3 independent acceptance checkpoints** | Vault, Trust AI, and Privacy & Compliance enforce distinct security invariants (`no-store`/30s timer, `HUMAN_ONLY`/`409`, `dry_run: true`) and must be validated separately. |
| **D-09** | **No fabricated dashboard metrics; no demo data during redesign** | `DashboardPage` only displays real API data (`getMeta()`). Demo data is deferred until all redesign phases and regression tests pass. |

---

## 2. Unresolved Questions for Phase 3 Implementation

1. **Compliance Officer UI in `MembersPage.tsx`:** Backend Platform Admin endpoints exist for Compliance Officer provisioning/revocation, while `MembersPage.tsx` currently only exposes `vault_revealer` Platform Admin controls. **Question:** Should Phase 3A keep `MembersPage.tsx` scoped strictly to existing UI endpoints, or wire Compliance Officer UI in a separate backend-aligned task? *(Default: preserve existing `MembersPage.tsx` API scope unless explicitly expanded.)*
2. **Destructive Confirmation Dialogs in Compliance (`window.confirm`):** `ComplianceOverviewPage`, `DsarDetailPage`, `LegalHoldsPage`, `RetentionPage`, and `EvidenceSection` currently use browser `window.confirm(...)`. **Question:** In Phase 3D-3, should those be migrated to the accessible `Modal` primitive (and unit tests updated from `vi.spyOn(window, 'confirm')` to modal button clicks), or kept as `window.confirm`?
3. **E2E `window.location.href` / Live Stack:** `e2e/identity.spec.ts`, `e2e/vendor-onboarding.spec.ts`, `e2e/vendor-to-contract.spec.ts`, and `e2e/privacy-compliance.spec.ts` require the live backend stack (`make up`, `make migrate`), whereas `forms.spec.ts`, `vault.spec.ts`, and `trust-ai.spec.ts` use `page.route` mocks. **Question:** Confirm whether the live Docker/Postgres stack is available for Phase 4 full E2E sign-off.
