# Contributing

1. **Spec first.** Behaviour comes from the SDD package. If the spec is wrong or missing, change the spec (and ADR if architectural) before the code. PRs reference requirement IDs (RT-xxx / FR-xxx).
2. **Branch** from `develop` using `feat/…`, `fix/…`, `chore/…`, `docs/…` (see [docs/git-workflow.md](docs/git-workflow.md)).
3. **Commit** with Conventional Commits: `type(scope): summary` — types `feat fix docs refactor test chore ci build perf security`; scope = module (`vendors`, `platform`, `web`, `infra`).
4. **Quality gates before pushing:** `make lint typecheck test secrets`. Install hooks: `pre-commit install --hook-type pre-commit --hook-type commit-msg`.
5. **Tenant safety is mandatory:** every tenant-owned table has `tenant_id`, forced RLS, grants for the non-owner role, and a cross-tenant negative test.
6. **AI rules:** only the AI gateway talks to providers; `private_only` never falls back to cloud; AI never approves/signs; humans approve consequential actions.
7. **Module boundaries:** no cross-module table access or imports of another module's internals; use published interfaces/events.
8. **No secrets or real customer data**, ever. Use synthetic data.
9. Open a PR using the template; one approving review (two for CODEOWNERS security paths); CI must be green; squash-merge with a conventional title.

Code style: Python — ruff (format+lint), mypy strict, 100 cols. TypeScript — ESLint, Prettier, `strict`, no `any`. Tests: `tests/<layer>/test_<subject>.py`, function names `test_<behaviour>_<expected>`; web tests colocated `*.test.tsx`.
