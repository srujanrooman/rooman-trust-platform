# CI/CD Foundation

Workflow: `.github/workflows/ci.yml`. Trigger: pull requests and pushes to `main`/`develop`.

```text
PR → format check → lint → type check → unit+security tests → integration tests (Testcontainers)
   → secret scan + dependency audit → build images → compose smoke test → merge approval
```
Jobs: `backend-quality` (Python 3.12 blocking; 3.14 non-blocking until POC-1), `frontend-quality`, `security`, `build-validation`.

**Not in scope for Step 12:** deployment/promotion automation (later steps; see Step 10 DEVOPS-CI-CD-STANDARDS and ADR-017).
**Status:** the workflow file has been written but has **not been executed on GitHub** (no remote yet). Equivalent steps were run locally; see the Step 12 validation record.
**To harden before relying on it:** pin actions by commit SHA; add container image scanning and SBOM; add Playwright E2E job; set required checks per `docs/branch-protection.md`.
