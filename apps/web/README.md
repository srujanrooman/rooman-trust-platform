# Rooman Trust — Frontend (`apps/web`)

React 19 + TypeScript + Vite web application for the Rooman Trust platform.

## Prerequisites

- **Node.js**: `>=24` (tested with Node 26)
- **npm**: `10+`
- Running Rooman Trust backend API (default `http://127.0.0.1:8000`)

## Setup

```bash
cd apps/web
npm ci
cp .env.example .env   # optional; defaults to http://127.0.0.1:8000
```

## Environment Variables

| Variable            | Default                 | Description                               |
| ------------------- | ----------------------- | ----------------------------------------- |
| `VITE_API_BASE_URL` | `http://127.0.0.1:8000` | Base URL for the Rooman Trust backend API |

## Common Commands

```bash
npm run dev            # Start Vite dev server on http://localhost:5173
npm run build          # Typecheck (tsc -b) and build production bundle to dist/
npm run preview        # Preview the production build locally
npm run typecheck      # Run TypeScript typechecking (tsc -b --noEmit)
npm run lint           # Run ESLint
npm run format:check   # Check Prettier formatting
npm run format         # Auto-format with Prettier
npm test               # Run Vitest unit/component test suite
npm run test:coverage  # Run Vitest with V8 coverage
npm run e2e            # Run Playwright end-to-end tests
npm run generate:api   # Regenerate src/services/api-schema.d.ts from docs/openapi/openapi.json
```

## Project Structure

```text
apps/web/src/
├── app/                 Router setup (App.tsx) and app-level tests
├── components/          Application shell, navigation (Shell.tsx)
├── services/            API client (api.ts), auth provider (auth.tsx), generated OpenAPI types
├── shared/              Theme primitives (Card, Button, StatCard, Table, etc.), ErrorBoundary, motion
└── modules/
    ├── audit/           Audit trail viewer & CSV/JSON export (/audit)
    ├── contracts/       Contracts, templates, signing portal, external share
    ├── documents/       Document library & folders (/documents)
    ├── forms/           Form builder, analytics, portal integrations, public & internal submissions
    ├── identity/        Login, registration, invitations, members, enterprise identity/SCIM
    ├── notifications/   Notification inbox & delivery preferences (/notifications)
    ├── privacy_compliance/  DSARs, controls, legal holds, retention, RoPA inventory (/compliance)
    ├── settings/        Tenant preferences (/settings)
    ├── trust_ai/        AI overview, review queue, result detail, settings (/ai-review)
    ├── vault/           Secrets vault, health, security dashboard & settings (/vault, /security)
    └── vendors/         Vendor directory & risk detail (/vendors)
```

## Route Map

### Public Routes

- `/login`, `/register`, `/accept-invitation`, `/forgot-password`, `/reset-password`
- `/shared-contract/:token` (external contract review)
- `/sign/:token` (contract signing portal)
- `/f/:token` (public form submission)

### Authenticated Routes (inside `Shell`)

- `/` — Workspace dashboard & search
- `/team` — Tenant members & roles
- `/vendors`, `/vendors/:id` — Vendor management
- `/documents` — Document library
- `/contracts`, `/contracts/templates`, `/contracts/:id` — Contract lifecycle
- `/forms`, `/forms/analytics`, `/forms/portal`, `/forms/:id`, `/forms/:id/submit`, `/form-submissions`, `/form-submissions/:id` — Forms & submissions
- `/vault`, `/vault/health`, `/vault/:id`, `/security`, `/security-dashboard` — Vault & security
- `/enterprise-identity` — Directory & SCIM management
- `/ai-review`, `/ai-review/queue`, `/ai-review/results/:resultId`, `/ai-review/settings` — Trust AI
- `/compliance`, `/compliance/requests/:id`, `/compliance/controls`, `/compliance/controls/:id`, `/compliance/holds`, `/compliance/retention`, `/compliance/inventory` — Privacy & compliance
- `/audit` — Audit trail & exports
- `/notifications`, `/notifications/preferences` — Notification center
- `/settings` — Tenant settings
