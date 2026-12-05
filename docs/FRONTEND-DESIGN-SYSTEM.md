# Rooman Trust — Frontend Design System (`FRONTEND-DESIGN-SYSTEM.md`)

**Date:** 2026-12-05  
**Brand Reference:** Official Rooman Technologies website (`https://rooman.com/`)

---

## 1. Verified Official Rooman Brand Research

Inspected on `https://rooman.com/` (Homepage, About, Build, Products, Transform, Contact):

- **Positioning & Messaging:** **"Staff. Train. Build. Transform."** — AI workforce, training, staffing, GCC services, AI products, and enterprise transformation. Hero: *"AI Transformation For Every Stage Of Your Journey"*; subhero: *"Reimagine what AI can do For you."*
- **Company Information:** Rooman Technologies Pvt Ltd, founded in Bengaluru in 1999; delivery hubs in Bengaluru, Dubai, and Singapore; headquarters at #30, 12th Main, 1st Stage, Rajajinagar, Bengaluru – 560 010.
- **Live AI Products:** `HireAI`, `CRM Voice Agent`, `AI Tutor`, `Edu ERP` (plus `StartupVarsity`).
- **Product Distinction:** **Rooman Trust** is a distinct enterprise trust, vendor governance, compliance, and AI-review SaaS product under Rooman Technologies—not a training portal or marketing brochure.
- **Verified Visual Assets & Computed Styles (`rooman.com`):**
  - **Primary Font:** `Mona Sans` (`mona-sans-latin.woff2`, variable weight `200–900`, **SIL Open Font License v1.1**, permitting bundling & redistribution with license notice).
  - **Page Canvas:** `#FAFAFA` (`rgb(250, 250, 250)`).
  - **Primary Ink & Dark Surface:** `#1A1C1E` (`rgb(26, 28, 30)`).
  - **Brand Accents:** `#508CCC` (Partnership blue pill), `#F9D460` (Warm yellow subhero highlight), `#E85338` (Hiring/AI Agents), `#F79E33` (AI Products/Upskilling), `#2D7A3E` (Learning), `#6D73C2` (GCC Services).
  - **Logos:** Dark-on-light (`logo-rooman-2x.webp`, `307×80` natural) and light-on-dark (`logo-rooman-light.svg`), to be bundled locally under `src/assets/brand/`.

---

## 2. Token Separation: Verified Brand Tokens vs. Enterprise SaaS Adaptations

| Category | Token | Value | Notes |
| --- | --- | --- | --- |
| **Verified** | `--font-sans` | `'Mona Sans', ui-sans-serif, system-ui, sans-serif` | Bundled `.woff2` + SIL OFL 1.1 license |
| **Verified** | `--color-surface` | `#fafafa` | Observed `rooman.com` body background |
| **Verified** | `--color-ink` / `--color-brand` | `#1a1c1e` | Observed primary ink, CTA, and dark card surface |
| **Verified** | `--color-brand-accent` | `#508ccc` | Non-text accents & pill fills (with `#1a1c1e` ink) only |
| **Verified** | `--color-brand-warm` | `#f9d460` | Warm highlight accent |
| **Adaptation** | `--color-surface-elevated` | `#ffffff` | Proposed SaaS card/table surface (`1px solid #e5e7eb`) |
| **Adaptation** | `--color-surface-subtle` | `#f4f5f7` | Proposed table header / subtle container background |
| **Adaptation** | `--color-ink-muted` | `#525866` | Secondary labels & metadata |
| **Adaptation** | `--color-link` / `--color-focus` | `#1d4ed8` | Accessible links & `2px` `:focus-visible` rings |
| **Adaptation** | Semantic Status | Success `#15803d`/`#dcfce7`, Warning `#92400e`/`#fef3c7`, Danger `#b91c1c`/`#fee2e2`, Info `#1e40af`/`#dbeafe` | Standardized compliance & risk badges/alerts |
| **Adaptation** | Radii & Elevation | Card `12px`, Control `8px`, Pill `9999px`; subtle card/modal shadows | Compact enterprise density (replacing `40px` marketing radii) |

---

## 3. WCAG 2.1 AA Contrast Verification

| Foreground on Background | Contrast Ratio | WCAG 2.1 AA | Rule |
| --- | ---: | --- | --- |
| `#1A1C1E` on `#FAFAFA` | `16.37:1` | PASS | Primary text on canvas |
| `#1A1C1E` on `#FFFFFF` | `17.09:1` | PASS | Primary text on cards/tables |
| `#525866` on `#FFFFFF` / `#FAFAFA` | `7.13:1` / `6.83:1` | PASS | Muted/secondary text |
| `#508CCC` on `#FFFFFF` / `#FAFAFA` | `3.52:1` / `3.37:1` | **FAIL (normal text)** | **Prohibited for normal text on light surfaces** |
| `#1A1C1E` on `#508CCC` | `4.85:1` | PASS | Dark text on accent pill |
| `#1D4ED8` on `#FFFFFF` | `6.70:1` | PASS | Links & focus outlines on light surfaces |
| `#FFFFFF` on `#1A1C1E` | `17.09:1` | PASS | Primary buttons & dark sidebar |
| `#D1D5DB` / `#93C5FD` on `#1A1C1E` | `11.60:1` / `9.48:1` | PASS | Sidebar links & Sign out |
| `#15803D` on `#DCFCE7` | `4.57:1` | PASS | Success badge/alert |
| `#92400E` on `#FEF3C7` | `6.37:1` | PASS | Warning badge/alert |
| `#B91C1C` on `#FEE2E2` | `5.30:1` | PASS | Danger badge/alert |

---

## 4. Shared UI Component System (`src/shared/theme/`)

Phase 2 establishes a single reusable component system (avoiding per-module visual divergence):
- `BrandLogo` (`variant="light" | "dark"`, `Trust` badge)
- `Button` (`primary`, `secondary`, `danger`, `ghost`, `sm`/`md`)
- `Badge` (`neutral`, `info`, `success`, `warning`, `danger`, `accent`)
- `Card` (`#FFFFFF`, `1px solid #E5E7EB`, `12px` radius)
- `Alert` (`info`/`success` -> `role="status"`, `warning`/`danger` -> `role="alert"`)
- `Breadcrumbs` (`<nav aria-label="Breadcrumb">`, `aria-current="page"`)
- `Input` (`useId()`, `aria-invalid`, `aria-describedby`, `role="alert"` error)
- `Table`, `TableContainer`, `Th`, `Td` (`overflow-x-auto`, sticky header styling, `.tabular-nums`)
- `Modal` (`role="dialog"`, `aria-modal="true"`, initial focus, `Tab`/`Shift+Tab` trap, `Escape` & backdrop close, focus restoration, exact `body.style.overflow` lock/restore; single active modal limitation documented)
- `focusUtils.ts` (shared focus trap, body scroll lock, and `useMediaQuery`)
- **Gap Identified for Phase 3:** `Select` and `Textarea` wrappers (matching `Input` label/error/focus semantics) should be added to `src/shared/theme/` before Phase 3A `MembersPage` / Phase 3B `Vendors` & `Contracts` so select/textarea controls stay visually consistent.
