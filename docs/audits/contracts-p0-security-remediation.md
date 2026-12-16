# Contracts P0 Security & Wiring Remediation Report

**Branch:** `feat/production-readiness-and-audit-remediation` (base `1c2f2fb`)
**Date:** 2026-12-16
**Scope:** ROAD-P0-01 … P0-07 only (no P1/P2/P3 work)
**Status:** Implemented and verified locally. **Uncommitted** — awaiting review/approval to commit.

## 1. Verification of reported fixes (before changing anything)

| Item | Result |
|---|---|
| Delegation URL | Verified in code: UI called `/actions/delegate`; backend route is `/approvals/{stage_no}/delegate`. Fixed in `1c2f2fb`; re-verified by a Vitest request assertion. |
| Editor preload | Verified: `initialText=""` was fixed to the current version text. **Additional defect found:** the preload used `innerText`, which is unsupported outside browsers and ignores escaping; replaced with an escaped `<br>`-joined render. |
| AI routing policy values | Verified: Settings now sends `private_only`/`cloud_allowed`; legacy stored values display as `private_only`. Vitest added. |
| Negotiation rounds visibility | Verified: section renders with zero rounds; "No negotiation rounds yet" empty state added; Vitest creates the first round. |
| **New defect** | `ContractDetailPage` gated the Delegate control on `contract.delegate`, a permission that does not exist in the catalogue, so the control never rendered for anyone. Now gated on `contract.approve` + `pending_approval`. |

## 2. Per-task results

| Task | Already present? | Implemented now |
|---|---|---|
| P0-01 WebSocket | No | New `collab.py`: `contract.edit` + editable-status check on **every** `draft_sync` (DB re-read, cached 5 s per connection), external users refused, tenant/RLS scoped, rich HTML sanitized, malformed/oversized frames handled (error frame, 1003 after 5, 1009), 4403/4401 close codes, Redis pub/sub fan-out + Redis presence hash with in-memory fallback. Client: 4403 handling, error frames, 300 ms debounce. |
| P0-02 Share leak | No | `access_shared_contract` returns only `is_external` comments and redlines; internal author labels/rationale no longer exposed. |
| P0-03 Delegation | URL fix only | Caller must hold the stage `required_role`, `tenant_admin`, or be the current delegate (same policy as `approve_stage`). Delegate must be an active internal member **of this tenant**, hold `contract.approve`, and not be the caller. Success audit enriched; denial audit written in a separate transaction **after** the failed one is released. |
| P0-04 Grants + guards | No | Migration `0035` grants `DELETE` on `contract_approval` only. `MUTABLE_STATUSES` (editable + `renewing`) enforced on create/decide redline, external redline, custom fields, create/close negotiation round (HTTP 409 `CONTRACT_NOT_EDITABLE`). UI hides those controls on frozen contracts. |
| P0-05 Sanitizer | No | `sanitize_rich_html` now uses `nh3` with an explicit allowlist (see §4); applied to autosave, WebSocket, and version restore. |
| P0-06 Schemas | No | New `enterprise_schemas.py`; **zero** `dict[str, Any]` request bodies remain in `contracts/router.py` (20 endpoints). |
| P0-07 Preview | No | `render_preview` rejects external users (403). Editor preload fixed (see §1). |

## 3. Files changed

Backend: `api/app.py`, `modules/contracts/{_common,catalogue,documents,enterprise,router,service}.py`, **new** `collab.py`, `enterprise_schemas.py`, `migrations/versions/20270103_0035_contract_approval_delete_grant.py`, `pyproject.toml` (+`nh3`, dev `fakeredis`), `requirements.lock` (+`nh3`, `redis`, `fakeredis`).
Frontend: `ContractDetailPage.tsx`, `ContractDetailEnterpriseSection.tsx`, `RichContractEditor.tsx`.
Tests: **new** `tests/integration/test_contracts_p0_security.py` (15), `tests/unit/test_contracts_collab_hub.py` (7), `apps/web/src/modules/contracts/p0.test.tsx` (7), `apps/web/src/modules/settings/SettingsPage.test.tsx` (2); extended `test_contracts_documents.py` (+31 sanitizer cases), `test_migrations.py` (+2, head → `0035`); updated `test_contracts_enterprise.py`, `test_tenant_isolation.py`.

## 4. Sanitizer policy
Tags: `a b blockquote br code div em h1–h6 hr i li mark ol p pre s span strike strong sub sup table tbody td tfoot th thead tr u ul`. Attributes: `a[href,title]`, `td/th[colspan,rowspan]` — no `style`/`class`/`id`, so no CSS. URL schemes `http`, `https`, `mailto`; relative and `//host` URLs denied. `script`/`style` bodies, comments, SVG/MathML, forms, frames, images removed. Links forced to `rel="noopener noreferrer"`. Input is capped **before** parsing so no half-open tag can survive.

## 5. Database migration
`0035` (revises `0034`; renumbered from 0027–0029 when merging `main`, whose own migrations now occupy 0027–0032): `GRANT DELETE ON contract_approval TO trust_app`; downgrade revokes it. Historical `0004` untouched. Verified on real PostgreSQL 17: privilege absent at `0034`, present at `0035`, other `0004` tables not widened, downgrade reverses it. Alembic has a single head `0035`.

## 6. Test execution (this machine, real PostgreSQL 17 via Docker)

| Check | Result |
|---|---|
| Unit + security (`tests/unit tests/security`) | **262 passed**, 0 skipped |
| Integration (`tests/integration -m integration`) | **275 passed, 2 skipped** (`test_services_compose.py`: "compose stack not requested") |
| New P0 integration suite | 15 passed |
| Frontend Vitest | **89 passed** (run with `--maxWorkers=2`; see note) |
| `ruff check` / `ruff format --check` | clean (CI invocation) |
| `mypy src` | no issues (176 files) |
| `lint-imports` | 4 kept, 0 broken |
| `check_no_secrets.py` | ok |
| `eslint`, `tsc`, `prettier --check` | clean |
| Alembic heads | `['0035']` |

Notes: unit and integration directories share file basenames, so they must run as separate pytest invocations (as `make test` does). With default parallelism, 7–11 unrelated frontend tests (documents/forms/privacy) timed out at 5 s while Docker and other containers were loading the machine; they pass at `--maxWorkers=2`. Not a regression from this change, but CI timing on a loaded runner could hit the same flake.

## 7. Defects found and fixed during verification
1. Delegate UI gated on non-existent permission (§1).
2. Existing test asserted live draft sync on an **executed** contract (the bug class P0-04 closes); updated to assert refusal.
3. First-join presence was lost over Redis because pub/sub has no replay; join now waits for the subscription, and degrades (no wait) when Redis is down.
4. A nested DB session in the delegation denial audit could exhaust the pool; restructured.

## 8. Remaining limitations / unresolved
- **Browser-side DOMPurify not added** (roadmap suggested it): dependency not present and the server is now the single trusted sanitizer for all three rich-HTML entry points.
- **WebSocket token travels in the query string** (existing design); it can appear in access logs. Not changed.
- **Role revocation** applies to a live socket within 5 s (authorization cache), not instantly.
- **Redis presence** uses a 10-minute TTL; a crashed worker's entries linger until expiry or the next join/leave refresh.
- **External comments** are visible to all holders of any share link on the same contract (comments carry no per-link id).
- **Not guarded by design** (legitimately used after execution): comments, collaborators, share-link creation, obligations/evidence.
- Closing a still-open negotiation round is blocked once a contract is frozen (per roadmap); open rounds on such contracts stay open.
- `PUT custom-fields` for `fill_fields` collaborators is also status-guarded.
- Schema tightening is a deliberate behavior change: over-long strings and malformed enums now return 422 instead of being silently truncated/coerced.

## 9. External requirements
- **Production multi-worker co-authoring needs `TRUST_REDIS_URL`**; without it each worker has isolated rooms (single-process behavior).
- Docker is required to run the PostgreSQL integration suite locally.

## 10. Readiness
All seven P0 tasks are implemented and verified by automated tests against real PostgreSQL. Ready for review. Not committed or pushed.
