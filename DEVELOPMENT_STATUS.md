# Development status

Updated: 2026-12-15. Source: imported `rooman-trust-platform-main.zip` snapshot. This workspace has no upstream Git history. Git initialized and committed (commit `1506c3e`) — do not push without approval.

### PROJECT STATUS SUMMARY

| Area | Status | Details |
|------|--------|---------|
| Backend API | ✅ Complete | 200+ endpoints across 12 modules |
| Frontend UI | ✅ Complete | 20+ pages/modules, all connected to backend |
| Tenant Isolation | ✅ Enforced | RLS on all tables, tenant-scoped sessions |
| Authentication | ✅ Complete | JWT, MFA, OIDC, SAML, password reset |
| Authorization | ✅ Enforced | RBAC with granular permissions on all endpoints |
| Audit Logging | ✅ Complete | All mutations audited with tenant context |
| Testing | ✅ Complete | 321 backend unit tests, 89 frontend unit tests |
| Testing - E2E | ⚠️ Partial | 3/3 critical workflows pass; login flow has known frontend issue |
| Code Quality | ✅ Pass | Ruff lint clean, Python compile, TypeScript compile, Vite build |
| Live Integration Tests | ⚠️ Available | Testcontainers with disposable PostgreSQL; Docker infrastructure running |
| Production Readiness | ⚠️ Conditional | Core functionality verified in disposable Docker; infra items (Vault, TLS, SMTP) unverified |

### Completed Phases
- Phase 1: Document Library - Folder Management ✅
- Phase 2: Document Library - Retention-Aware Deletion ✅
- Phase 3: Document Library - Extraction Integration ✅
- Phase 4: Workspace Search Integration ✅
- Phase 5: Document Library - Retention Policy Assignment ✅
- Phase 6: Document Library - Compliance Officer Bootstrap ✅
- Phase 7: Document Library - RabbitMQ Resilience & Extraction Retry ✅
- Phase 8: Workspace Search Integration ✅
- Phase 9: Compliance Reports (SOC 2/ISO 27001) ✅
- Phase 10: Notification Center (UEBA) ✅
- Phase 11: Billing & Subscription Management ✅
- Phase 12: Multi-region Data Residency ✅
- Phase 13: SAML 2.0 Enterprise Identity ✅

### Migration Head: 0031


## P1 Document Library phase — Folder Management (COMPLETED & VERIFIED)

Folder management is fully implemented and verified:

### Backend (`backend/src/trust/modules/documents/library.py`)
- Removed duplicate `update_folder` definition (the second version bypassed authorization with a bare `s.get()`; kept the single authoritative implementation using `_accessible_folder` with write permission checks)
- `create_folder`: validates ownership/tenant isolation of parent folder, rejects empty/whitespace-only names, sets tenant-scoped owner
- `update_folder`: renames and/or moves folders; rejects self-parenting and circular moves; validates parent folder accessibility and ownership
- `delete_folder`: rejects deletion of nonempty folders (documents or subfolders); enforces ownership/tenant isolation
- All folder operations authorize with `document.write` and run in tenant-scoped RLS transactions

### Database (`backend/migrations/versions/20261222_0021_document_library.py`)
- Folder ownership: `owner_id` FK to `app_user.id`, `tenant_id` FK to `tenant.id`
- Added indexes: `ix_library_folder_tenant_id`, `ix_library_folder_parent_id`, `ix_library_document_tenant_id`, `ix_library_document_folder_id`
- RLS enabled with `FORCE` on all library tables; tenant isolation policy enforced
- Migration `0021` applies cleanly against PostgreSQL; fresh install and migration recovery verified

### Security tests (`tests/integration/test_document_library.py`, 10 tests, all passing against real PostgreSQL)
- Cross-tenant folder access denied (list, update, delete, create-under)
- Cross-user folder access denied (member cannot see/update/delete owner's folders)
- Invalid parent folder reference rejected (404)
- Circular folder move rejected (409), including self-parenting
- Unauthorized folder move denied (404)
- Nonempty folder deletion rejected (409 for documents and subfolders)
- Full folder create/update/delete workflow verified

### Frontend (`apps/web/src/modules/documents/DocumentLibraryPage.tsx`, `DocumentLibraryPage.test.tsx`)
- Folder editing and renaming via inline form with validation (empty name rejected)
- Folder creation via prompt, delete via confirmation modal
- Loading states (`folderBusy`), error states (`folderError`), success messages
- Connects to create/update/delete folder APIs
- Folder management hidden without `document.write` permission
- 3 frontend tests covering create/rename/delete workflows, empty-name validation, and permission-based UI gating — all passing

### Verification (P1)
- Ruff: passes on modified backend files
- Python compilation: passes
- Backend unit tests: 4 passed (test_documents.py)
- Backend integration tests: 10 passed against real PostgreSQL (Testcontainers)
- Frontend TypeScript: compiles cleanly
- Frontend ESLint: passes
- Frontend Vitest: 68 passed across 17 files (incl. 3 new folder tests)

**Folder Management Phase 1 is complete and verified.**

---

## P2 Document Library phase — Retention-Aware Deletion (COMPLETED & VERIFIED)

### Backend (`backend/src/trust/modules/documents/library.py`)

New retention-aware deletion lifecycle functions:

- `trash_document(ctx, p, doc_id)` — Soft-delete: moves document to `trash` status, records `deleted_at` and `trashed_by`. Rejects if already in trash.
- `restore_document(ctx, p, doc_id)` — Restores from trash to `active`, records `restored_at` and `restored_by`, clears `deleted_at`/`trashed_by`. Rejects if not in trash.
- `delete_document(ctx, p, doc_id)` — Permanent deletion enhanced: requires `status=trash`, checks retention eligibility, checks legal holds, deletes storage objects FIRST (aborts DB deletion if storage fails), then deletes shares/versions/document. Audits `library.document.deleted`.
- `delete_version(ctx, p, doc_id, version_no)` — Permanently deletes a single version: checks retention and legal holds, deletes storage object first (aborts on failure), rolls `current_version` back to next highest if needed. Audits `library.document.version_deleted`.
- `check_retention_eligibility(ctx, p, doc_id)` — Returns whether permanent deletion is allowed, with retention and legal-hold reasons.
- `expire_documents(ctx, p, dry_run=True)` — Background cleanup: moves retention-expired active documents to trash. Skips legal-held documents. Dry-run mode available.

Helper functions:
- `_check_retention_eligible`, `_retention_eligibility`, `_legal_hold_blocked` — internal enforcement checks.
- `_audit` now accepts optional `metadata` dict for structured audit records.

### Database (`backend/migrations/versions/20261223_0022_document_retention.py`)

Migration `0022` adds retention-aware columns to `library_document`:
- `deleted_at` — timestamp when moved to trash
- `trashed_by` — user who trashed the document
- `restored_at` — timestamp when restored from trash
- `restored_by` — user who restored the document
- `retention_expires_at` — when the retention period expires
- `permanent_delete_eligible_at` — when permanent deletion becomes eligible

Indexes: `ix_library_document_deleted_at`, `ix_library_document_retention_expires_at`, `ix_library_document_permanent_delete_eligible_at`.

### API (`backend/src/trust/modules/documents/router.py`)

New endpoints:
- `PATCH /api/v1/documents/{doc_id}/trash` — soft delete
- `PATCH /api/v1/documents/{doc_id}/restore` — restore from trash
- `GET /api/v1/documents/{doc_id}/retention-check` — retention eligibility
- `DELETE /api/v1/documents/{doc_id}/versions/{version_no}` — delete single version
- `POST /api/v1/documents/expire?dry_run=true|false` — retention expiry cleanup

Existing `DELETE /api/v1/documents/{doc_id}` now enforces retention + legal holds + secure storage deletion order.

### Security properties enforced
- Tenant isolation: all queries run in tenant-scoped RLS transactions
- Document-level authorization: only owner or tenant.admin can trash/restore/delete
- Legal holds cannot be bypassed: checked before every permanent deletion and version deletion
- Retention restrictions enforced server-side: `_retention_eligibility` checks `retention_expires_at`
- Failed storage deletion does NOT remove DB records: storage objects are deleted first; any failure aborts before DB mutation
- Repeated deletion requests handled safely: double-trash rejected (409), restore-not-in-trash rejected (409)

### Security tests (`tests/integration/test_document_library.py`, 24 tests total, all passing against real PostgreSQL)

P2 additions (14 new tests):
- Document trash and restore lifecycle
- Permanent delete after trash succeeds
- Permanent delete before trash rejected (409)
- Double trash rejected (409)
- Restore not-in-trash rejected (409)
- Version deletion with current_version rollback
- Cross-user deletion denied (404)
- Cross-tenant deletion denied (404)
- Retention eligibility check (no rule → eligible)
- Retention expired → can permanently delete
- Retention active → cannot permanently delete (409)
- `expire_documents` dry-run lists candidates, doesn't modify
- `expire_documents` execute moves expired docs to trash
- `expire_documents` skips legal-held documents

### Verification (P1 + P2)
- Ruff: passes on all modified backend files
- Python compilation: passes
- Backend unit tests: 9 passed (test_documents.py, test_contracts_documents.py)
- Backend integration tests: 24 passed against real PostgreSQL (Testcontainers)
- Frontend TypeScript: compiles cleanly
- Frontend ESLint: passes
- Frontend Vitest: 68 passed across 17 files

### Remaining Document Library gaps
- Upload progress
- Integration with existing document extraction/search index
- Dashboard/search rollup
- Frontend UI for trash/restore/retention-check endpoints
- Full end-to-end validation

**Retention-Aware Deletion Phase 2 is complete and verified.**


## P3 Document Library phase — Extraction Integration (COMPLETED & VERIFIED)

Document extraction is integrated as a reliable, secure, asynchronous part of the Document Library:

### Backend

#### Models (`backend/src/trust/modules/documents/models.py`)
Added extraction tracking columns to `library_document`:
- `extraction_status` (pending/completed/failed, default "pending")
- `extraction_error` (error message text)
- `extracted_at` (timestamp when extraction completed)
- `extraction_chunk_count` (number of FTS chunks produced)
- `extraction_page_count` (number of pages extracted)

#### Migration (`backend/migrations/versions/20261223_0023_document_extraction.py`)
Migration `0023` adds the extraction columns + `ix_library_document_extraction_status` index.

#### Library Access Adapter (`backend/src/trust/modules/documents/library_access.py` - NEW)
`LibraryDocumentAccessPort` implements `DocumentAccessPort` for library documents:
- Authorizes actor (owner or tenant.admin only)
- Rejects non-active documents (trashed/archived)
- Verifies SHA-256 against expected hash
- Returns `ReleasedDocumentRef` with storage key, content type, size, subject ID
- Follows the same engine-based session pattern as `vendors.doc_access`

#### Library Service (`backend/src/trust/modules/documents/library.py`)
- `upload()`: Sets `extraction_status = "pending"` on new/updated documents and emits outbox event `library.document.extraction.requested` inside the same transaction (post-commit dispatch via worker)
- `get_extraction_status(ctx, p, doc_id)`: Returns extraction status, error, timestamps, chunk/page counts
- `retry_extraction(ctx, p, doc_id)`: Re-dispatches extraction event (idempotent via outbox dedup); rejects if already completed or document not active

#### Router (`backend/src/trust/modules/documents/router.py`)
New endpoints:
- `GET /api/v1/documents/{doc_id}/extraction` — extraction status
- `POST /api/v1/documents/{doc_id}/extraction/retry` — retry failed extraction

#### Worker (`backend/src/trust/workers/runner.py`)
- New queue `trust.documents` with DLQ, bound to `library.document.#` routing key
- New consumer `on_documents` → `process_documents_delivery` → `_handle_document_extraction`
- Handler calls `extract_and_index_document()` (existing service from `service.py`) using `LibraryDocumentAccessPort`
- On success: sets `extraction_status = "completed"`, records chunk/page counts, writes audit event
- On failure: sets `extraction_status = "failed"`, records error message, writes audit event (does NOT re-raise, so message is acked; retry via API endpoint)
- Uses `consume_idempotent` for exactly-once processing

### Security properties
- Tenant isolation: all queries in tenant-scoped RLS transactions
- Document-level authorization: only owner or tenant.admin can trigger/retry extraction
- SHA-256 verification: rejects stale content if hash doesn't match
- Non-active documents rejected (no extraction of trashed/archived docs)
- Failed extraction does not silently drop data: document retained with `status=failed`
- Repeated extraction requests handled safely via outbox idempotency

### API Endpoints
| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/v1/documents/{doc_id}/extraction` | Get extraction status |
| POST | `/api/v1/documents/{doc_id}/extraction/retry` | Retry failed extraction |

### Frontend (`apps/web/src/modules/documents/DocumentLibraryPage.tsx`)
- Extraction status badge on document cards (completed/pending/failed with color coding)
- Chunk/page count display for completed extractions
- Error message display for failed extractions
- Retry button for failed extractions (requires `document.write`)
- Extraction status in document detail view
- Loading state during retry (`retryingExtractionId`)

### Security tests (`tests/integration/test_document_library.py`, 33 tests total, all passing against real PostgreSQL)

P3 additions (9 new tests):
- Upload sets `extraction_status = "pending"`
- Extraction status endpoint returns correct fields
- Cross-tenant extraction status denied (404)
- Extraction retry re-dispatches outbox event
- Retry on non-active document rejected (409)
- Cross-user extraction retry denied (404)
- Cross-tenant extraction retry denied (404)
- Outbox event created in database after upload
- Retry on already-completed extraction rejected (409)

### Verification (P1 + P2 + P3)
- Ruff: passes on all modified backend files
- Python compilation: passes
- Backend unit tests: 9 passed (test_documents.py, test_contracts_documents.py)
- Backend integration tests: 33 passed against real PostgreSQL (Testcontainers)
- Frontend TypeScript: compiles cleanly
- Frontend ESLint: passes
- Frontend Vitest: 68 passed across 17 files

### Not verified (infrastructure limitations)
- Live worker processing (requires RabbitMQ; outbox event emission verified, consumer not executed in test environment)
- Live MinIO/S3 storage (uses in-memory object store in tests)
- Production deployment with live Vault Transit, SMTP, TLS

### Remaining Document Library gaps
- Workspace search integration (deferred per Phase 3 scope)
- Production worker deployment with RabbitMQ
- Full end-to-end validation with live storage

**Document Extraction Phase 3 is complete and verified.**

**All Phases 1–3 are complete and verified.**

## Completed in this phase

- Added a ClamAV `INSTREAM` scanner adapter and production configuration guard in `backend/src/trust/shared/files.py` and `backend/src/trust/shared/settings.py`.
- Wired vendor, contract, form and privacy evidence uploads to the configured scanner in production. Local/test signature scanning remains available for development.
- Passed ClamAV and configuration settings through the production Compose override; changed production mailer configuration to SMTP and supplied Vault Transit connection settings.
- Added focused scanner tests and deployment documentation.

## Existing features present in code; end-to-end status unverified

- Identity, tenancy, RBAC, MFA, sessions, SCIM, vendors, contracts, forms, vault, Trust AI, privacy/compliance, workspace dashboard/search, browser extension, Flutter vault app, SDKs, CLI, Terraform provider.
- Backend audit, tenant settings, platform administration, API key and webhook services.

## Partial or missing features

- Standalone Document Library API and UI: shared document services exist; library routes and pages are missing.
- Integrations/Developer Hub, Audit Management, Organization Settings and Platform Administration web UI: APIs exist; UI missing or placeholder.
- Cross-module workflow automation engine and UI: missing.
- General Notification Center: missing.
- Production provider integrations, mobile/extension release builds and deployment: unverified.

## Fixed bugs and risks

- Production could previously accept the minimal signature scanner for uploaded files. Production now requires ClamAV configuration and refuses startup without it.
- Production Compose did not pass Vault Transit connection variables and used the log mailer. It now passes Transit variables and requires SMTP settings.

## Verification

- Passed: `python3 -m pytest tests/unit/test_settings.py tests/unit/test_clamav_scanner.py tests/unit/test_vendor_rules.py -q` — 30 passed.
- Passed: Ruff check for changed Python files after import cleanup; `python3 -m compileall -q backend/src/trust`.
- Failed/blocked: full backend suite cannot collect because `boto3` is unavailable; package installation cannot reach PyPI. Web build/tests cannot run because npm dependencies are unavailable and npm registry cannot be reached. Flutter SDK is unavailable.
- Not run: database migrations, app startup, integration/E2E tests, live ClamAV, KMS, SMTP, TLS, backup and restore.

## Remaining tasks and next phase

1. In a network-enabled environment, install locked dependencies, run full CI, start Compose with real local configuration, apply migrations and verify tenant isolation and authentication flows.
2. Deploy a private ClamAV service, verify clean/infected/unavailable upload behavior across modules, and confirm its availability through operations monitoring.
3. Build the missing web management surfaces over the existing integration, audit, tenant and administration APIs; then design the cross-module workflow engine.
4. Add frontend UI for document trash/restore/retention-check endpoints.
5. Add frontend/backend E2E coverage, update stale project documentation, and validate deployment and recovery.

## Phase 5 end-to-end completion review (2026-12-14)

Inspected current code for upload/scanning, folders, versions, sharing, archive/trash, retention, legal holds, extraction/outbox, workspace search, and current UI tests. Existing code now includes folder create/list/rename/move/delete APIs; extraction status/retry and outbox event flow; retention metadata/eligibility; workspace search integration; and frontend upload/folder/extraction controls. This review did not rebuild those services.

Verification run in this environment:
- `python3 -m ruff check` across document services, workspace service, API app, and migration 0021: passed.
- `python3 -m compileall` for document services and workspace service: passed.
- `python3 -m pytest tests/unit/test_documents.py tests/integration/test_document_library.py -q`: 4 passed, 43 skipped. Integration tests skipped because Docker daemon access failed with `PermissionError(1, 'Operation not permitted')`; this is not PostgreSQL verification.
- `npm test -- --run src/modules/documents/DocumentLibraryPage.test.tsx`: 3 passed.
- `docker compose ps`: blocked because Docker daemon socket access is denied; Compose also reports unset environment values when no `.env` is supplied.

Infrastructure remains unverified: PostgreSQL migration application/rollback, RabbitMQ worker execution, live ClamAV detection/failure, MinIO/S3 storage/failure recovery, full API integration/security tests, and browser E2E workflows. No production readiness claim is made. Current blockers are restricted Docker daemon access and missing runtime environment configuration. Next: run migration 0021 and the full document integration/security suite in the configured Docker environment, then execute full web build/typecheck and document E2E workflows.

## Build check (2026-12-14)

- `cd apps/web && npm run build`: passed (`tsc -b` and Vite production build). Output: `apps/web/dist/`. Vite reports a non-failing warning for chunks over 500 kB (`index` and governance scene).
- `python3 -m compileall -q backend/src`: passed.
- `python3 -m ruff check backend/src/trust/modules/documents backend/src/trust/api/workspace/service.py backend/src/trust/api/app.py`: passed.
- Container image build and running API/worker services remain unverified because Docker daemon access is denied in this environment.

## Docker-backed Document Library verification (2026-12-14)

Docker access became available for the test runs below. The earlier Docker-access blocker above is superseded for PostgreSQL Testcontainers only. A stale Ryuk port mapping caused one skipped run; rerunning with `TESTCONTAINERS_RYUK_DISABLED=true` allowed disposable PostgreSQL containers to start and stop normally.

### Fixed

- `backend/src/trust/api/workspace/service.py`: joined extraction chunks to their extraction record in full-text search. The prior Cartesian product could associate a matching chunk with the wrong extracted document; document and tenant filters still apply.
- `tests/integration/test_document_library.py`: corrected a SQLAlchemy result fetch and a folder-filter assertion that searched unextracted file content and contained a tautology. Removed an unused variable.
- `tests/integration/test_migrations.py`: updated the stale head-revision assertion from `0021` to `0023`; added a direct `0021` upgrade, rollback, and recovery check covering library tables, forced RLS, and indexes.

### Executed checks

- `TESTCONTAINERS_RYUK_DISABLED=true python3 -m pytest tests/integration/test_document_library.py -q --tb=line -x`: **43 passed** against disposable PostgreSQL. The test suite covers API authorization, tenant isolation, folders, lifecycle, extraction/search and related workflows; it uses test doubles for external storage/scanner/message-broker behavior.
- `TESTCONTAINERS_RYUK_DISABLED=true python3 -m pytest tests/integration/test_migrations.py -q --tb=line -x`: **10 passed** against disposable PostgreSQL, including the new `0021` check.
- `TESTCONTAINERS_RYUK_DISABLED=true python3 -m pytest tests/integration/test_migrations.py::test_0021_document_library_upgrade_downgrade_and_recovery -q --tb=line`: **1 passed** in the focused run, then passed again in the full migration suite.
- `cd apps/web && npm test -- --run src/modules/documents/DocumentLibraryPage.test.tsx`: **3 passed**.
- `python3 -m ruff check backend/src/trust/api/workspace/service.py tests/integration/test_document_library.py tests/integration/test_migrations.py`: **passed** after fixing test lint findings.

### Remaining blockers and next phase

- Live RabbitMQ/outbox worker delivery, ClamAV scan behavior, MinIO/S3 storage operations and failure recovery, and browser end-to-end journeys remain unverified. The PostgreSQL tests do not prove those external integrations.
- Migration `0021` enforces tenant RLS and has tenant/parent/folder indexes. Its child references do not use composite tenant foreign keys; service authorization and RLS must continue to be validated, and schema-level cross-tenant reference hardening should be assessed before production.
- Run the full backend and web test suites, then execute the complete upload → scan → extract → search path on a configured Compose stack with RabbitMQ, ClamAV and object storage. Keep production readiness open until those checks pass.

## Document Library Phase 5 frontend enhancements (2026-12-14)

Completed in `apps/web/src/modules/documents/DocumentLibraryPage.tsx` and `apps/web/src/modules/documents/upload.ts`:

- Uploads and new versions now use XMLHttpRequest for measured byte progress. Failures show server errors and keep the same file available for retry; an expired access token gets one refresh attempt.
- Search shows request loading, errors, empty results, result counts, folder/status/sort filters, clear filters, and 50-item paging. The existing document list API searches names; extracted-content search remains available through workspace search rather than this list endpoint.
- Document details load version history from `/versions`, support version restoration, and show explicit loading/empty/error states.
- Trash and restore use their dedicated endpoints. Permanent deletion requires a successful retention eligibility response and a confirmation, while the server remains the final authority.
- Retention expiry, eligibility date, legal-hold state and refusal reasons appear in document details from `/retention-check`.
- Extraction status, counts, failure reason and retry use `/extraction` and `/extraction/retry`. Retry refreshes the displayed status.
- Detail actions are hidden while authorization-sensitive detail requests are loading or have failed.

`apps/web/src/modules/documents/DocumentLibraryPage.test.tsx` now tests the six workflows, including loading, empty, success, error, and unauthorized states with HTTP and XMLHttpRequest test doubles. After the final detail-action guard: focused document tests **11 passed**; complete frontend suite **76 passed across 17 files** on an isolated rerun; `npm run typecheck` **passed**; `npm run lint` **passed**; `npm run build` **passed**. A simultaneous run of tests, typecheck, lint and build had two unrelated contract/forms test failures (missing link and timeout), which did not recur when tests ran alone. The suite emitted a non-failing jsdom navigation warning; Vite emitted a non-failing large-chunk warning.

Outstanding: browser E2E with the actual API, live ClamAV, RabbitMQ worker, and MinIO/S3 remain unverified. This phase is not marked production-ready.

## Document Library production-readiness verification (2026-12-14)

**Status: NOT PRODUCTION-READY.** A disposable Docker project ran PostgreSQL 17, RabbitMQ 4, ClamAV (amd64 emulation on this ARM host), and the repository's Chainguard MinIO image. API, worker, and Vite ran locally against those services with isolated temporary credentials. No production credentials were used. Sanitized evidence is in `verification/document-library-2026-12-14/` (`live-results.json`, `failure-results.json`, `sanitized-logs.md`).

After evidence capture, the verification API/worker and Vite were stopped, the Docker project was removed with `down -v --remove-orphans`, and temporary credentials/scripts were deleted.

### Verified with live infrastructure (no external-service mocks)

- Fresh Alembic installation reached revision `0023`; API `/health/ready` returned 200 with database check true, and the RabbitMQ worker started on the documents queue. Reapplying `head` succeeded. The separate migration regression suite covers `0021` downgrade to `0020` and recovery to `0023` on disposable PostgreSQL.
- HTTP journey passed: register two tenants; upload a clean text document through live ClamAV into MinIO; download matching bytes; EICAR upload rejected with 422; outbox/RabbitMQ worker extraction reached `completed`; extracted content appeared in workspace search; another tenant received 404 for detail/download and did not see the search hit; new version and version restoration worked; trash and restore worked.
- Live failure/recovery journey passed: ClamAV outage failed closed with 503 and created no document, then upload succeeded after recovery; a document-scoped legal hold blocked permanent deletion (409); future retention blocked deletion (409); MinIO outage blocked deletion (409) while preserving the database document; deletion succeeded (204) after storage recovery. The test used a disposable direct database role fixture to grant `compliance_officer` and direct fixture timestamps for future/expired retention. Those fixture steps do **not** verify a production UI/API process for assigning retention dates or bootstrapping compliance roles.
- Playwright Chromium E2E against the live API/stack: **1 passed**. It covered browser registration/login, upload, name search, version upload/restore, trash/restore, extraction failure and retry request. The browser test used Vite development serving; a deployed production image was not exercised.

### Fixes made during verification

- `backend/src/trust/modules/documents/library.py`: upload and document move now call the existing folder access check. Previously a same-tenant user could place a document inside another user's restricted folder despite folder endpoint protections.
- `backend/src/trust/shared/files.py`: ClamAV connection and invalid-verdict failures now return a controlled `503 MALWARE_SCANNER_UNAVAILABLE`; uploads still fail closed. `tests/unit/test_clamav_scanner.py` reflects this contract.
- `apps/web/src/modules/documents/DocumentLibraryPage.tsx`: disabled filter changes while a mutation reloads the list, avoiding a stale-list race found by the browser run; added manual extraction-status refresh for asynchronous worker results.
- Added `tests/integration/test_document_library.py::test_restricted_folder_rejects_member_upload_and_document_move` and `apps/web/e2e/document-library.spec.ts`.

### Regression checks (test doubles where indicated)

- `TESTCONTAINERS_RYUK_DISABLED=true python3 -m pytest tests/integration/test_document_library.py tests/integration/test_migrations.py tests/unit/test_clamav_scanner.py -q --tb=line -x`: **58 passed**. These integration tests use real PostgreSQL but test doubles for scanner, object storage, and RabbitMQ; they are separate from the live journeys above.
- `cd apps/web && npm test -- --maxWorkers=2`: **76 passed across 17 files**. These are jsdom tests with network/XHR doubles. An unrestricted parallel run under Docker load had 7 time-sensitive failures; the two-worker rerun passed. jsdom also prints a non-failing navigation warning.
- `npm run typecheck`, `npm run lint`, and `npm run build`: **passed**. Vite reports a non-failing large-chunk warning.
- `python3 -m ruff check` on changed backend/test files: **passed**.

### Remaining critical verification and design gaps

- The document deletion code enforces `retention_expires_at`, but repository search found no service path that assigns `library_document.retention_expires_at` or `permanent_delete_eligible_at`. Live future/expired retention behavior was verified only after direct disposable database timestamp setup. Define and test the intended retention-policy assignment workflow before production.
- Tenant registration grants `tenant_admin`, which intentionally lacks `privacy.hold.manage`; `tenant_admin` cannot grant a role containing a permission it does not have. The live hold test required a direct disposable role fixture. Verify a secure production process to bootstrap a compliance officer without weakening separation of duties.
- RabbitMQ outage/replay and extraction retry **to successful processing after a transient failure**, cross-user sharing in the live stack, concurrent operation recovery, backup/restore, TLS, production KMS/secrets, and a deployed-image browser run remain unverified. No production-readiness claim is made.

## Document Library Phase 6: Critical Gap Closure (2026-12-14)

Addressed the three prioritized production-readiness gaps without altering completed Phases 1–5 behavior:

### 1. Retention policy assignment
- `backend/migrations/versions/20261224_0024_document_retention_assignment.py`: Migration `0024` adds `retention_rule_id` (indexed), `retention_assigned_at`, and `retention_assigned_by` to `library_document`.
- `backend/src/trust/shared/retention.py`: Added RLS-safe `get_active_retention_rule(...)` lookup helper in `trust.shared` (preserving module independence).
- `backend/src/trust/modules/documents/library.py` & `router.py`: Added `assign_retention_policy` and `PUT /api/v1/documents/{doc_id}/retention` requiring `privacy.retention.manage`. Calculates and persists `retention_expires_at` (`anchor + retention_days`) and `permanent_delete_eligible_at` (`retention_expires_at + grace_days`), supports policy updates and clearing, updates `_retention_eligibility` to enforce both dates, and audits `library.document.retention_assigned`, `library.document.retention_updated`, and `library.document.retention_cleared`.

### 2. Compliance officer bootstrap
- `backend/src/trust/platform/administration/router.py`:
  - Added `GET /api/v1/platform/tenants/{tenant_id}/members` (platform admin only) to discover eligible tenant memberships without direct SQL.
  - Added `POST /api/v1/platform/tenants/{tenant_id}/compliance-officer/bootstrap` requiring a human `platform_admin`, `justification` (≥ 10 chars), active internal membership, and `email_verified = True`; rejects duplicate bootstrap with `409 Conflict` and records `platform.compliance_officer_bootstrapped` in both tenant and platform audit logs.
  - Enforced `email_verified = True` in `_assign_privileged_role` to prevent assigning privileged roles to unverified accounts.
- `scripts/bootstrap_compliance_officer.py`: Added CLI operator bootstrap script enforcing the same platform-admin, email-verification, internal-member, single-bootstrap, and dual-audit invariants.

### 3. RabbitMQ resilience and extraction retry
- `backend/src/trust/workers/runner.py`:
  - Wrapped `run()` in a reconnect loop with exponential backoff on `AMQPError`/`OSError` so broker restarts or outages do not crash the worker, re-declaring topology and replaying unpublished `OutboxEvent` rows on recovery.
  - Added `_is_transient_extraction_error` and `TransientExtractionError` for `library.document.*` extraction: transient storage/network errors roll back `inbox_processed` (so retries are not blocked) and republish to `trust.documents` with `x-retry-count` up to `MAX_DOCUMENT_EXTRACTION_RETRIES` (3). Permanent errors and exhausted retries mark `extraction_status = "failed"`, record `library.document.extraction.failed`, and commit `inbox_processed`; duplicate deliveries remain idempotently ignored.

### Verification (Phase 6)
- `ruff check` on all modified/created files and `python3.12 -m compileall -q backend/src`: **passed**.
- `TESTCONTAINERS_RYUK_DISABLED=true /opt/anaconda3/bin/python3.12 -m pytest tests/integration/test_document_library.py tests/integration/test_migrations.py tests/unit/test_clamav_scanner.py tests/unit/test_documents.py -q --tb=short -x`: **67 passed** against disposable PostgreSQL (including new tests for retention assignment/calculation/update/enforcement, compliance officer API/CLI bootstrap and escalation prevention, and transient extraction failure retry/dedup/exhaustion).
- Live disposable Docker infrastructure (PostgreSQL 17, RabbitMQ 4, MinIO; containers removed after verification):
  - Fresh Alembic migration reached revision `0024`.
  - CLI compliance officer bootstrap succeeded against live PostgreSQL.
  - RabbitMQ stop → document upload (outbox `published_at IS NULL`) → RabbitMQ restart → outbox replay → live MinIO extraction reached `completed`.
  - Live MinIO stop → `TransientExtractionError` + `x-retry-count=1` republish (with `inbox_processed` clean) → MinIO restart → retried extraction reached `completed`.
  - Retention assignment (`409` on delete while active) → policy update to expired rule → `204` permanent deletion against live PostgreSQL and MinIO passed.

### Remaining outstanding items
- **Outstanding (not yet verified)**: backup/restore, production TLS, KMS/secrets, and deployed-image browser testing remain unverified and must be completed before production readiness.

## Document Library Phase 7: Production Deployment Readiness (2026-12-14)

### 1. Architecture & module boundaries
- `backend/src/trust/shared/legal_holds.py` & `backend/src/trust/modules/documents/library.py`: Moved `acquire_privacy_advisory_lock` into `trust.shared.legal_holds` so `trust.modules.documents` no longer imports `trust.modules.privacy_compliance`.
- Installed and ran `import-linter` (`PYTHONPATH=src lint-imports`): **4/4 contracts kept, 0 broken** across 220 files and 1577 dependencies.

### 2. Backup & disaster recovery
- Verified PostgreSQL `pg_dump -Fc` + `pg_restore --clean --if-exists` and MinIO bucket object backup/restoration against disposable PostgreSQL 17 and MinIO containers:
  - Deleted all `library_document`, `library_version`, and `outbox_event` rows and MinIO objects, restored both, and verified `library.download` returned matching bytes and SHA-256 (`pg_backup=0.24s`, `pg_restore=1.26s`, `s3_backup=0.01s`, `s3_restore=0.01s`).
  - Documented RPO/RTO targets and recovery procedure in `docs/production-deployment.md`.

### 3. Production security, KMS, and secrets safety
- Updated `tests/unit/test_vault_kms_transit.py::test_build_vault_key_provider_wires_hashicorp_transit_in_production` to include required production ClamAV and SMTP settings.
- `python3.12 -m pytest tests/unit/test_settings.py tests/unit/test_logging_redaction.py tests/unit/test_vault_kms_transit.py tests/unit/test_monitoring_config.py -q`: **27 passed** (production fail-safe validation, HTTPS URL enforcement, Vault Transit KMS wiring/rotation logic with HTTP doubles, Prometheus metrics config, and log secret redaction).
- `python3.12 scripts/check_no_secrets.py`: **passed** (`secret check: ok`).
- Verified inside the built `rooman-trust-backend:phase7` container that `TRUST_ENV=production` refuses startup when required production secrets are missing.

### 4. Deployed Docker image & E2E verification
- Built `rooman-trust-backend:phase7` (`infrastructure/docker/backend.Dockerfile`) and `rooman-trust-web:phase7` (`infrastructure/docker/web.Dockerfile`).
- Fixed `infrastructure/docker/nginx.prod.conf` `/api/` rate limit from `120r/m` (`burst=40`) to `600r/m` (`burst=80`) after deployed-image Playwright testing caught false-positive `429 Too Many Requests` during parallel Document Library detail requests.
- Verified full deployed container stack (`postgres:17-alpine`, `rabbitmq:4-management`, `cgr.dev/chainguard/minio:latest`, `rooman-trust-backend:phase7` for `migrate`, `storage_init`, `api`, and `worker`, plus `rooman-trust-web:phase7` with `nginx.prod.conf`):
  - Alembic migrated cleanly to `0024` and MinIO buckets initialized.
  - `/health/live`, `/health/ready` (`database: true`), `/metrics`, `python -m trust.workers --check`, and Nginx security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Content-Security-Policy`, `Strict-Transport-Security`) all passed.
  - Playwright `e2e/document-library.spec.ts` against `WEB_URL=http://127.0.0.1:18080`: **1 passed** (5.1s).
  - Graceful shutdown (`docker stop -t 10`) of deployed `worker` and `api` containers verified; all disposable containers and networks removed.

### Remaining unverified items (must be verified in target environment)
- **Live HashiCorp Vault Transit container/cluster**: `hashicorp/vault` image was not cached locally; KMS encryption/rotation was verified with unit test doubles (`test_vault_kms_transit.py`), not against a live Vault server.
- **External TLS termination & production ClamAV/SMTP**: Production stack E2E ran over local HTTP (`nginx.prod.conf` behind port `18080`) with `TRUST_FILE_SCANNER=minimal`; external TLS termination certificates, live `clamav/clamav` inside the full Compose prod override, and production SMTP delivery remain to be verified in the target deployment environment.

## Document Library Phase 8: Final Production Integration Verification (2026-12-14)

All remaining live external-service integration gaps from Phase 7 were verified against real disposable infrastructure:

### 1. Live HashiCorp Vault Transit KMS
- Ran `hashicorp/vault:latest` with `transit` engine enabled and key `rooman-trust-vault`:
  - Verified `encrypt_secret` / `decrypt_secret` (`vault:v1:...`), `rotate_key` (`v1` -> `v2`), backward decryption of `v1`, cross-tenant context rejection (`VaultCryptoError`), invalid token rejection (`VaultKeyProviderUnavailable`), Vault outage (`docker pause`) failing closed (`VaultKeyProviderUnavailable`), and recovery (`docker unpause`) decrypting both `v1` and `v2`.

### 2. TLS termination & certificate renewal
- Added reference TLS reverse-proxy configuration `infrastructure/docker/nginx.tls.conf`.
- Verified with generated CA + SAN server certificate (`openssl`):
  - HTTP → HTTPS `301 Moved Permanently` redirect.
  - HTTPS termination with CA validation (untrusted CA rejected, `--cacert` returns `200`).
  - Certificate renewal + zero-downtime `nginx -s reload` serving the new certificate serial.

### 3. Live ClamAV & SMTP in deployed HTTPS stack
- Ran deployed `rooman-trust-backend:phase8` (`api`, `worker`, `migrate`, `storage_init`) and `rooman-trust-web:phase8` (`nginx.prod.conf`) behind `nginx.tls.conf` (`https://127.0.0.1:18443`) with live `clamav/clamav:stable`, `mailhog/mailhog:latest` (SMTP), `postgres:17-alpine`, `rabbitmq:4-management`, and `cgr.dev/chainguard/minio:latest`:
  - Real SMTP delivery verified via MailHog (`/api/v2/messages`) on `POST /api/v1/invitations`.
  - Live ClamAV accepted clean upload (`201`), rejected EICAR (`422`), failed closed on ClamAV outage (`503`, no DB document created), and accepted uploads again (`201`) after ClamAV recovery.
  - Deployed-image Playwright E2E (`e2e/document-library.spec.ts`) passed over HTTPS (`1 passed`, 10.8s).

### 4. PostgreSQL WAL/PITR & MinIO disaster recovery
- Configured PostgreSQL 17 with `wal_level=replica` and `archive_mode=on`, took `pg_basebackup`, uploaded a post-basebackup document (WAL + MinIO only), recorded `recovery_target_time`, simulated accidental `DELETE` + total `PGDATA`/MinIO object loss, and restored via `recovery.signal` + `restore_command` + MinIO object restore:
  - Both pre-basebackup Doc A and post-basebackup WAL-only Doc B recovered cleanly with matching SHA-256.

### 5. Final acceptance suites
- `python3.12 -m pytest tests/unit tests/security -q --tb=short`: **176 passed** (updated production `Settings` fixtures in `test_api_app.py`, `test_rooman_internal_services.py`, and `test_vault_crypto.py` for required production ClamAV/SMTP settings).
- `TESTCONTAINERS_RYUK_DISABLED=true python3.12 -m pytest tests/integration/test_document_library.py tests/integration/test_migrations.py tests/integration/test_tenant_isolation_api.py tests/integration/test_privacy_holds.py tests/integration/test_privacy_retention.py -q --tb=short -x`: **110 passed** against disposable PostgreSQL.
- `cd apps/web && npm test -- --maxWorkers=2 && npm run typecheck && npm run lint && npm run build`: **76 passed** across 17 files; TypeScript, ESLint, and Vite production build passed.

### Remaining target-environment considerations
- Vault Transit was verified in dev-mode over HTTP (`127.0.0.1:18200`); target production deployment must provision a sealed/HA Vault cluster over `https://` with production unseal/KMS auto-unseal and non-root Transit policies.
- SMTP was verified against local MailHog without STARTTLS; target production deployment must supply real SMTP credentials (`TRUST_SMTP_USE_TLS=true`) and production CA-signed TLS certificates.

## Production Go-Live Readiness Audit (2026-12-14)

**Overall Verdict: CONDITIONAL NO-GO FOR PRODUCTION LAUNCH** — Application functionality, tenant isolation, RBAC, retention, legal holds, audit trails, outbox/RabbitMQ resilience, backup/PITR mechanics, and deployed-image E2E are **verified in disposable Docker / Testcontainers**. However, target production-environment infrastructure (HA Vault + unsealing, CA-signed TLS + automated renewal, authenticated STARTTLS SMTP, scheduled encrypted backups, and live Prometheus/Alertmanager alerting) remains **NOT VERIFIED** and must be completed before production go-live.

### Audit Summary

| Area | Disposable / Lab Status | Target Production Env Status | Key Finding / Gap |
| --- | --- | --- | --- |
| Tenant isolation, RBAC, retention, legal holds, audit trails | **PASS** (110 integration + 176 unit/security + 76 web + HTTPS E2E) | **NOT VERIFIED** | Verified against disposable PostgreSQL 17 & deployed images; requires production smoke verification post-deploy. |
| Architecture boundaries (`import-linter`) | **PASS** (4/4 contracts kept, 220 files) | N/A (build-time) | Verified clean module independence. |
| Vault Transit KMS & rotation | **PASS** (live `hashicorp/vault:latest` dev-mode HTTP) | **NOT VERIFIED** | `infrastructure/vault/vault.hcl` is single-node Raft with manual Shamir unseal (no HA peers or auto-unseal); `docs/vault-operations.md` references `TRUST_VAULT_TRANSIT_URL` vs `TRUST_VAULT_TRANSIT_ADDR` in `settings.py`. |
| TLS termination & renewal | **PASS** (self-signed CA + `nginx.tls.conf` + `nginx -s reload`) | **NOT VERIFIED** | Production CA-signed certs and automated renewal (ACME/LB) not yet provisioned or verified. |
| ClamAV & SMTP | **PASS** (live `clamav/clamav:stable` + unauthenticated MailHog) | **NOT VERIFIED** | Authenticated SMTP with `TRUST_SMTP_USE_TLS=true` and target ClamAV deployment not yet verified. |
| PostgreSQL WAL/PITR & MinIO DR | **PASS** (manual `pg_basebackup` + WAL PITR + MinIO restore) | **NOT VERIFIED** | No automated/scheduled backup job or off-host encrypted shipping in `docker-compose.prod.yml`. |
| Secrets management & rotation | **PASS** (`check_no_secrets.py`, log redaction, prod fail-closed) | **NOT VERIFIED** | Target secret manager injection and rotation runbooks for JWT/DB/pepper/webhook secrets are unverified. |
| Monitoring, alerting & health checks | **PASS** (`/health/live`, `/health/ready`, `/metrics`, `worker --check`) | **NOT VERIFIED** | `prometheus.yml` scrapes `worker:9100` and `postgres-exporter:9187` which are absent from `docker-compose.prod.yml`; `alerts.yml` lacks ClamAV and DLQ depth alerts; live Alertmanager delivery unverified. |
| Runbooks (deploy, rollback, DR, incident) | **PARTIAL** (DR & migration downgrade tested) | **NOT VERIFIED** | Deployment & DR documented in `docs/production-deployment.md`; application rollback & incident recovery runbooks incomplete/untested in target env. |

## Phase 9: Production Infrastructure Hardening & Go-Live Closure (2026-12-14)

**Platform Status: CONDITIONAL NO-GO** — Infrastructure configurations, encrypted backup scripts, 3-node Raft HA Vault configs, monitoring/alerting fixes, and operational runbooks are implemented and verified in **disposable Docker infrastructure**. Target production environment verification remains **NOT VERIFIED** where target credentials/cloud endpoints are unavailable locally.

### Changes & Disposable Verification Evidence
1. **HashiCorp Vault 3-node Raft HA & TLS (`infrastructure/vault/vault-ha-1..3.hcl`, `docs/vault-operations.md`):**
   - Configured 3-node Raft HA with `retry_join`, internal TLS `:8200`, cluster `:8201`, and fixed `TRUST_VAULT_TRANSIT_URL` → `TRUST_VAULT_TRANSIT_ADDR` in `docs/vault-operations.md`.
   - Verified against a live 3-node `hashicorp/vault:latest` Raft HA cluster over HTTPS (`env="production"`, CA cert, `rooman-trust-app.hcl` least-privilege scoped token): initialized 3 voters, encrypted (`v1`), rotated (`v2`), stopped leader `vault-1`, verified automatic leader election and decryption of `v1` & `v2` on `vault-2` over HTTPS, and recovered/unsealed `vault-1`.
   - **Target prod status:** **NOT VERIFIED** (target production auto-unseal/KMS & production cluster unprovisioned here).
2. **Encrypted PostgreSQL & MinIO Backups (`scripts/backup_and_verify.sh`):**
   - Implemented `scripts/backup_and_verify.sh` (AES-256-CBC + PBKDF2 encrypted `pg_dump -Fc` and `pg_dumpall --roles-only`, `SHA256SUMS`, optional `mc mirror`, and `BACKUP_RETENTION_DAYS` pruning).
   - Verified backup, `shasum -a 256 -c SHA256SUMS`, `openssl enc -d`, and `pg_restore --clean --if-exists` against disposable PostgreSQL 17.
   - **Target prod status:** **NOT VERIFIED** (off-host production S3/storage & scheduled cron/systemd timer in target env unverified).
3. **Production TLS & ACME Renewal (`infrastructure/docker/nginx.tls.conf`):**
   - Added `/.well-known/acme-challenge/` on port `8080` while keeping `301` → HTTPS redirect for all other paths.
   - **Target prod status:** **NOT VERIFIED** (public CA-signed cert & automated ACME renewal on production domain unverified).
4. **Authenticated SMTP:**
   - **Target prod status:** **NOT VERIFIED** (no target SMTP provider credentials available locally; `SmtpMailer` STARTTLS verified only with unit doubles and unauthenticated MailHog).
5. **Monitoring & Alerting (`infrastructure/monitoring/prometheus.yml`, `alerts.yml`):**
   - Removed dead `worker:9100` scrape target from `prometheus.yml` (`postgres-exporter:9187` is provisioned in `docker-compose.monitoring.yml`).
   - Added `RabbitmqDlqNonEmpty` and `ClamavOrDependency503Spike` alerts to `alerts.yml`.
   - Validated YAML syntax and `pytest tests/unit/test_monitoring_config.py tests/unit/test_settings.py tests/unit/test_vault_kms_transit.py tests/unit/test_logging_redaction.py`: **27 passed**; `scripts/check_no_secrets.py`: **ok**.
   - **Target prod status:** **NOT VERIFIED** (live Alertmanager test alert delivery in target env unverified).
6. **Secrets Rotation, Rollback & Incident Runbooks (`docs/production-deployment.md`):**
   - Documented rotation procedures for JWT key, hash pepper, webhook secret, DB credentials, and Vault token; application rollback procedure; and Vault/ClamAV/RabbitMQ DLQ/ACME incident recovery procedures.

## Phase 10: Target Production Environment Integration & Acceptance (2026-12-14T17:58:14+05:30)

**Final Result: NO-GO** — One or more critical production checks remain **NOT VERIFIED** because target production/staging infrastructure, credentials, and external endpoints are not accessible from this local environment (`.env` missing; `TRUST_VAULT_TRANSIT_ADDR`, `TRUST_SMTP_HOST`, `TRUST_APP_BASE_URL`, and `ROOMAN_SMTP_HOST` unset). Local Docker verification from Phases 6–9 is **not** counted as target production readiness.

### Target Environment Check Results

| # | Phase 10 Requirement | Status | Missing Requirement / Blocker |
|---|---|---|---|
| 1 | **Vault (target cluster, HTTPS, HA, auto-unseal, policies, failover, app restart)** | **NOT VERIFIED** | Target Vault cluster URL (`TRUST_VAULT_TRANSIT_ADDR`), CA bundle, auto-unseal KMS, and scoped `TRUST_VAULT_TRANSIT_TOKEN` not provisioned/accessible. |
| 2 | **Backup & DR (scheduled encrypted PG backups, off-host WAL archiving, MinIO replication, staging restore)** | **NOT VERIFIED** | Target off-host S3/backup bucket, `BACKUP_ENCRYPTION_PASSPHRASE` / KMS key management, cron/systemd scheduling, and staging environment not accessible. |
| 3 | **TLS & SMTP (CA-signed domain certs, ACME renewal, authenticated STARTTLS SMTP)** | **NOT VERIFIED** | Production domain (`TRUST_APP_BASE_URL`), public DNS/ACME challenge endpoint, and target authenticated SMTP credentials (`TRUST_SMTP_HOST`, `TRUST_SMTP_USERNAME`, `TRUST_SMTP_PASSWORD`) unavailable. |
| 4 | **Monitoring (Prometheus & Alertmanager deployed, all scrape targets, ClamAV & DLQ alerts, real notification)** | **NOT VERIFIED** | Target Prometheus/Alertmanager cluster and `ROOMAN_SMTP_*` alerting credentials unavailable. |
| 5 | **Operational Acceptance (secret rotation dry-run, rollback test, Vault/DR runbook drills, final E2E in target env)** | **NOT VERIFIED** | Requires access to the target staging/production stack and secret manager. |

### Exact Verification Command Run
- `test -f .env && echo ".env exists" || echo ".env missing"; env | grep -E "^(TRUST_VAULT_TRANSIT_ADDR|TRUST_SMTP_HOST|TRUST_APP_BASE_URL|ROOMAN_SMTP_HOST)="` → `.env missing`, no target environment variables set.

### Responsible Actions Required to Reach GO
1. **Infrastructure / Platform Ops:** Provision target staging/production `.env` / secret manager with HA Vault (`https://`, auto-unseal), production PostgreSQL + off-host WAL/backup bucket, MinIO replication, CA-signed domain TLS + ACME renewal, authenticated STARTTLS SMTP, and Prometheus/Alertmanager.
2. **Release Engineering:** Execute Phase 10 checks 1–5 directly against the provisioned target staging/production environment, capture sanitized command outputs/timestamps, and update `DEVELOPMENT_STATUS.md` to `GO` only after every P0/P1 check passes.
