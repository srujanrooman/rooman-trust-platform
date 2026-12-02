# Git Workflow

## Branches
| Branch | Purpose | Rules |
|---|---|---|
| `main` | Released, always deployable | Protected; PR only from `develop` or `hotfix/*`; tagged releases |
| `develop` | Integration branch | Protected; PR only; CI required |
| `feat/*`, `fix/*`, `chore/*`, `docs/*` | Short-lived work from `develop` | Delete after merge |
| `hotfix/*` | Urgent fix from `main` | Merge to `main` and back-merge to `develop` |

## Branch protection (to apply on the GitHub remote — cannot be set locally)
For `main` and `develop`: require PR; ≥1 approval (≥2 where CODEOWNERS security paths change); dismiss stale approvals;
require status checks `backend-quality`, `frontend-quality`, `security`, `build-validation`; require up-to-date branch;
require signed commits (recommended); block force-push and deletion; require linear history; include administrators.
`gh api` snippets are in [branch-protection.md](branch-protection.md).

## Commits
Conventional Commits (`feat(vendors): add onboarding case`). Breaking change: `feat!:` or `BREAKING CHANGE:` footer.

## Releases and tags
Semantic versioning `vMAJOR.MINOR.PATCH`; pre-1.0 while modules are being built (`v0.x`). Tags are created only on `main` after the release gates in `DEVOPS-CI-CD-STANDARDS.md`. Bootstrap tag: `v0.1.0-bootstrap` (not a release). A tag never implies production readiness.
CHANGELOG follows Keep a Changelog; images are tagged with the git SHA and promoted by digest (ADR-017).
