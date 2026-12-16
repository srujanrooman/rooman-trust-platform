# CI/CD Foundation

Workflow: `.github/workflows/ci.yml`. Trigger: pull requests and pushes to `main`/`develop`.

```text
PR → format check → lint → type check → unit+security tests → integration tests (Testcontainers)
   → secret scan + dependency audit → build images → compose smoke test → merge approval
```
Jobs: `backend-quality` (Python 3.12 **and** 3.14, both blocking), `frontend-quality`, `security`, `build-validation`, and `ci-summary`.
Triggers: pull requests to `main`/`develop` (opened, synchronize, reopened, ready_for_review), pushes to `main`/`develop`, and manual `workflow_dispatch`. There are no path filters, so no required check can be skipped by a file-scope rule.

**Required status checks** (use these exact names): `backend-quality (3.12)`, `backend-quality (3.14)`, `frontend-quality`, `security`, `build-validation`, `ci-summary`. `ci-summary` fails when any needed job failed, was cancelled or was *skipped*; GitHub treats a skipped required job as passing, and `build-validation` is skipped whenever an earlier job fails.

Integration tests need Docker/Testcontainers. Locally they skip without Docker; when `CI` is set a missing database **fails** the run instead. Every test under `tests/integration` is auto-marked `integration` (`tests/conftest.py`), because `-m integration` previously deselected 13 unmarked tests, including cross-tenant isolation and vault MFA replay.

**Not in scope for Step 12:** deployment/promotion automation (later steps; see Step 10 DEVOPS-CI-CD-STANDARDS and ADR-017).
**Status:** the workflow file has been written but has **not been executed on GitHub** (no remote yet). Equivalent steps were run locally; see the Step 12 validation record.
**To harden before relying on it:** pin actions by commit SHA; add container image scanning and SBOM; add Playwright E2E job; set required checks per `docs/branch-protection.md`.

## Verified security behaviour (regression-tested)

- **`GET /api/v1/settings`**: requires `tenant.admin`, rejects external/vendor users, and returns only `tenant_id` and `env` to tenant admins. CORS origins, allowed hosts, upload limits and docs exposure are returned to platform admins only.
- **Refresh tokens**: rotation is strict with **no grace window**. The session row is locked (`FOR UPDATE`); replaying an already-rotated credential is treated as theft and revokes the session. Two simultaneous refreshes with one cookie therefore yield one `200` and one `401`, and the session is dead afterwards. The web client prevents this by single-flighting within a tab and serialising across tabs with Web Locks (`navigator.locks`); a browser without Web Locks falls back to per-tab single-flight only. A user can still be signed out if an unrelated client replays an old cookie; that is intended.
- **API keys** (`/api/v1/integrations/*`): per-IP flood control runs before authentication (600/min), then a per-key quota after authentication. A Redis failure rejects the per-key check (fail closed).
- **Redis outage**: auth-abuse limiting (login, register, refresh, password reset, OIDC exchange, public forms) and the API-key IP bucket **fail closed in production** and fail open in development/test. Dev/test failing open is deliberate so local work does not need Redis. If Redis is not configured at all, limiting is off; production should always set `TRUST_REDIS_URL`.
- **Redis authentication**: `docker-compose.prod.yml` requires `REDIS_PASSWORD`; compose refuses to start without it (CI asserts this).
- **Production settings** reject: wildcard allowed hosts, plain-http CORS/base URL, placeholder secrets, missing Vault Transit config, and any mailer other than `smtp` (`log` and `file` are rejected).

## Migration renumbering (PR #15)

`origin/main` added `0026_notification_center`, which collided with this branch's `0026`. The branch's migrations were renumbered, so the chain is now linear:
`0025 workflow_tasks → 0026 notifications → 0027 workflow_state_machines → 0028 contract_negotiation_round`.

Developers who ran the branch's earlier `0026`/`0027` locally have an `alembic_version` that no longer matches any file. Do **not** drop the database. Either (a) `alembic downgrade 0025` using the *old* branch checkout first, then upgrade on the new one; or (b) if the data must be kept, inspect the schema and run `alembic stamp 0025` followed by `alembic upgrade head` only after confirming the old `workflow` / `contract_negotiation_round` objects are dropped (the new `0027`/`0028` use `CREATE TABLE` and will fail on existing tables). Disposable dev databases can simply be recreated.
