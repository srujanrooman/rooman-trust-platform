# Rooman Trust Contracts — Feature Completion Roadmap

**Repository:** `srujanrooman/rooman-trust-platform`  
**Audit Baseline:** `50 / 144` Fully Implemented (`34.72%` strict parity), `70` Partially Implemented, `3` Backend Only, `21` Missing  
**Date:** 2026-12-16  

> **P0 status (2026-12-16):** ROAD-P0-01 … P0-07 are implemented and verified locally (uncommitted). See [contracts-p0-security-remediation.md](../audits/contracts-p0-security-remediation.md) for files, tests, migration `0035` and remaining limitations.

---

## 1. Effort & Priority Summary

| Priority | Focus Area | Task Count | Estimated Effort (Person-Days) |
|---|---|---:|---:|
| **P0 — Critical** | Security defects, broken UI/API wiring, DB grants, state guards | 7 | 11 days |
| **P1 — Core Functionality** | Authoring, negotiation, approvals, e-signatures, obligations, lifecycle | 12 | 38 days |
| **P2 — Advanced Functionality** | Analytics, calendar, reporting, integrations, webhooks, admin customization | 8 | 34 days |
| **P3 — Enhancements** | Live AI worker & LLM providers, interactive Q&A, MS Word add-in, in-person signing | 6 | 32 days |
| **Total** | | **33** | **115 person-days (~23 person-weeks)** |

---

## 2. Dependency Order

1. **Phase 1 (P0):** Fix DB `DELETE` grant, WS auth/sanitization, external comment leak, delegation role check + UI URL, `EDITABLE_STATUSES` guards, HTML sanitizer (`nh3`/`bleach`), and Pydantic request schemas.
2. **Phase 2 (P1):** Unblock negotiation rounds UI, fix `RichContractEditor` initial content & modern editor, expose backend-only features (`auto_renew`, `parallel` approvals, template preview), complete multi-signer/signing-order/offline-sign UI, and wire `WebhookHttpSignatureAdapter` + commercial e-sign adapter.
3. **Phase 3 (P2):** Build visual calendar grid, full analytics/value KPIs, saved views, departments/choice lists, external API-key endpoints, and `platform/integrations` webhook dispatch.
4. **Phase 4 (P3):** Wire `AIGateway.execute_job()` worker + live `ApprovedCloudProvider` HTTP transport, add AI Q&A, MS Word add-in, and in-person signing.

---

## 3. Prioritized Tasks

### P0 — Critical (Security, Data Integrity & Broken Workflows)

#### `ROAD-P0-01`: Fix WebSocket `draft_sync` Authorization, HTML Sanitization & Multi-Worker Pub/Sub
- **Feature(s):** `ZC-D01`, `ZC-D02`
- **Current Status:** `PARTIALLY IMPLEMENTED`
- **Missing Functionality:** `draft_sync` lacks `contract.edit` check and HTML sanitization; `_COLLAB_ROOMS` is process-local.
- **Required Backend Changes:** Enforce `contract.edit` (or collaborator `owner`/`editor`) before accepting `draft_sync`; sanitize `rich_html` with parser-based allowlist (`nh3`/`bleach`); replace `_COLLAB_ROOMS` with Redis Pub/Sub.
- **Required Frontend Changes:** Handle `4403` / permission-denied gracefully in `RichContractEditor.tsx`.
- **Database/Migration Changes:** None.
- **Security Requirements:** Prevent read-only users from mutating/broadcasting drafts; strip all XSS vectors.
- **Tests Required:** Integration test verifying `viewer` cannot send `draft_sync` and XSS payloads are stripped.
- **Dependencies:** None.
- **Acceptance Criteria:** Read-only WS clients receive `4403` on `draft_sync`; sanitized HTML only; multi-worker broadcast works via Redis.
- **Estimated Effort:** 2 days | **Priority:** **P0**

#### `ROAD-P0-02`: Filter Internal Comments from External Share Links
- **Feature(s):** `ZC-D03`
- **Current Status:** `PARTIALLY IMPLEMENTED`
- **Missing Functionality:** `access_shared_contract` (`enterprise.py:722-775`) exposes internal `ContractComment` rows (`is_external=False`).
- **Required Backend Changes:** Filter `ContractComment.is_external == True` in `access_shared_contract` (or add explicit `visible_to_external` flag).
- **Required Frontend Changes:** None.
- **Database/Migration Changes:** None.
- **Security Requirements:** Zero leakage of internal legal/commercial comments to external share link holders.
- **Tests Required:** Integration test asserting internal comments are absent from `/contract-shares/{token}/access`.
- **Dependencies:** None.
- **Acceptance Criteria:** External share links return only external comments.
- **Estimated Effort:** 0.5 days | **Priority:** **P0**

#### `ROAD-P0-03`: Fix Approval Delegation URL & Role Authorization
- **Feature(s):** `ZC-E08`
- **Current Status:** `PARTIALLY IMPLEMENTED`
- **Missing Functionality:** UI calls `/actions/delegate` instead of `/approvals/{stage_no}/delegate`; backend lacks `required_role` check on delegator; UI uses raw UUID input.
- **Required Backend Changes:** Enforce caller holds stage `required_role` or `tenant_admin` in `delegate_approval_stage` (`enterprise.py:868`); add Pydantic schema `DelegateApprovalIn`.
- **Required Frontend Changes:** Fix URL in `ContractDetailPage.tsx:271` to `/api/v1/contracts/${id}/approvals/${stageNo}/delegate`; replace raw UUID input with tenant member dropdown.
- **Database/Migration Changes:** None.
- **Security Requirements:** Prevent unauthorized users with `contract.approve` from delegating stages assigned to other roles.
- **Tests Required:** Unit/integration test for role-checked delegation + Vitest test for UI call.
- **Dependencies:** None.
- **Acceptance Criteria:** Authorized approver can delegate stage end-to-end in UI; unauthorized role receives `403`.
- **Estimated Effort:** 1.5 days | **Priority:** **P0**

#### `ROAD-P0-04`: Grant `DELETE` on `0004` Tables & Add `EDITABLE_STATUSES` Guards
- **Feature(s):** `ZC-E03`, `ZC-D07`, `ZC-D08`, `ZC-C10`
- **Current Status:** `PARTIALLY IMPLEMENTED`
- **Missing Functionality:** `0004_contracts.py` omits `DELETE` grant for `trust_app`; `create_redline`, `decide_redline`, `update_custom_fields`, and `negotiation-rounds` lack `EDITABLE_STATUSES` checks.
- **Required Backend Changes:** Enforce `c.status in EDITABLE_STATUSES` in `enterprise.py:442, 500, 533, 1749, 1780`.
- **Required Frontend Changes:** Disable redline/custom-field/round mutation buttons on non-editable contracts.
- **Database/Migration Changes:** New Alembic migration granting `DELETE` on `contract_approval` (and `0004` tables where needed) to `trust_app`.
- **Security Requirements:** Prevent post-execution tampering with redlines, custom fields, and rounds.
- **Tests Required:** Integration test verifying `409 InvalidTransition` on executed/terminated contracts and `trust_app` stage rebuild.
- **Dependencies:** None.
- **Acceptance Criteria:** Executed/archived contracts reject mutations with `409`; stage rebuild succeeds under `trust_app`.
- **Estimated Effort:** 1.5 days | **Priority:** **P0**

#### `ROAD-P0-05`: Replace Regex HTML Sanitizer with Parser-Based Allowlist
- **Feature(s):** `ZC-C12`
- **Current Status:** `PARTIALLY IMPLEMENTED`
- **Missing Functionality:** `sanitize_rich_html` (`documents.py:318`) uses 3 regexes.
- **Required Backend Changes:** Replace regexes with `nh3` or `bleach` strict tag/attribute/URI-scheme allowlist.
- **Required Frontend Changes:** Sanitize rendered HTML with `DOMPurify` in `RichContractEditor.tsx`.
- **Database/Migration Changes:** None.
- **Security Requirements:** Block `data:`, `vbscript:`, SVG/MathML, and malformed-tag XSS.
- **Tests Required:** Unit tests in `test_contracts_documents.py` for XSS bypass vectors.
- **Dependencies:** None.
- **Acceptance Criteria:** All OWASP XSS test vectors stripped cleanly.
- **Estimated Effort:** 1 day | **Priority:** **P0**

#### `ROAD-P0-06`: Add Pydantic Request Schemas to All Enterprise Endpoints & Fix `SettingsPage` AI Policy
- **Feature(s):** `ZC-A14`, `ZC-J05`
- **Current Status:** `PARTIALLY IMPLEMENTED`
- **Missing Functionality:** 15+ endpoints in `router.py` accept raw `dict[str, Any]`; `SettingsPage.tsx:166-174` sends `local_only`/`local_first`/`disabled` instead of `private_only`/`cloud_allowed`.
- **Required Backend Changes:** Define strict Pydantic `BaseModel` schemas for all 15+ endpoints in `router.py`.
- **Required Frontend Changes:** Update `SettingsPage.tsx` AI routing policy options to `private_only` and `cloud_allowed`.
- **Database/Migration Changes:** None.
- **Security Requirements:** Strict input validation, max lengths, enum validation.
- **Tests Required:** Unit/API schema validation tests + Vitest for `SettingsPage`.
- **Dependencies:** None.
- **Acceptance Criteria:** Zero raw `dict[str, Any]` request bodies in `contracts/router.py`; `SettingsPage` saves cleanly.
- **Estimated Effort:** 2.5 days | **Priority:** **P0**

#### `ROAD-P0-07`: Block `external` Users in `render_preview` & Fix `ContractDetailEnterpriseSection` `initialText`
- **Feature(s):** `ZC-A02`, `ZC-C04`, `ZC-C12`
- **Current Status:** `PARTIALLY IMPLEMENTED`
- **Missing Functionality:** `render_preview` lacks `is_external(p)` check; `RichContractEditor` opens blank (`initialText=""`).
- **Required Backend Changes:** Add `if is_external(p): raise Forbidden(...)` in `enterprise.py:167`.
- **Required Frontend Changes:** Pass `currentVer.body_text` / `currentVer.rich_html` to `RichContractEditor` (`ContractDetailEnterpriseSection.tsx:207`).
- **Database/Migration Changes:** None.
- **Security Requirements:** Prevent external vendor access to internal templates.
- **Tests Required:** Integration test for `403` on external preview; Vitest asserting editor loads version text.
- **Dependencies:** `ROAD-P0-05`.
- **Acceptance Criteria:** Editor loads current version content; external users blocked from template preview.
- **Estimated Effort:** 2 days | **Priority:** **P0**

---

### P1 — Core Functionality

#### `ROAD-P1-01`: Unblock & Link Negotiation Rounds + Threaded Comments & Resolve UI
- **Feature(s):** `ZC-D07`, `ZC-D11`, `ZC-D13`
- **Current Status:** `PARTIALLY IMPLEMENTED`
- **Missing Functionality:** UI hides Negotiation Rounds when 0 rounds exist; no `negotiation_round_id` FK on redlines/comments; no Resolve button or threaded reply UI; `window.prompt()` used for round summary.
- **Required Backend Changes:** Add optional `negotiation_round_id` to `ContractRedline` and `ContractComment`.
- **Required Frontend Changes:** Always render Negotiation Rounds section with `New Round` button and modal summary form; add `Resolve` button (`POST /comments/{id}/resolve`) and threaded reply UI in `ContractDetailPage.tsx`.
- **Database/Migration Changes:** Migration adding nullable `negotiation_round_id` FK to `contract_redline` and `contract_comment`.
- **Security Requirements:** Maintain `EDITABLE_STATUSES` and external/internal scoping.
- **Tests Required:** Integration + Vitest + Playwright E2E for creating round 1, replying, and resolving comments.
- **Dependencies:** `ROAD-P0-04`.
- **Acceptance Criteria:** Users can create round 1, link redlines/comments, reply in threads, and resolve comments in UI.
- **Estimated Effort:** 3 days | **Priority:** **P1**

#### `ROAD-P1-02`: Upgrade Rich-Text Editor & Inline Track Changes / Redlining
- **Feature(s):** `ZC-C12`, `ZC-D08`, `ZC-D09`, `ZC-D10`
- **Current Status:** `PARTIALLY IMPLEMENTED` / `MISSING`
- **Missing Functionality:** `RichContractEditor.tsx` uses deprecated `document.execCommand()`; redlines are manual text-input forms rather than inline document track changes.
- **Required Backend Changes:** Store ProseMirror/TipTap JSON or inline `<ins>`/`<del>` span annotations linked to `ContractRedline`.
- **Required Frontend Changes:** Replace `execCommand()` editor with TipTap/ProseMirror with track-changes extension and inline comment anchors.
- **Database/Migration Changes:** Optional `anchor_range` JSONB on `contract_redline` and `contract_comment`.
- **Security Requirements:** Sanitize HTML on save (`ROAD-P0-05`).
- **Tests Required:** Vitest + E2E for inline edit, track change insert/delete, accept/reject.
- **Dependencies:** `ROAD-P0-05`, `ROAD-P0-07`.
- **Acceptance Criteria:** Users can toggle track changes, see inline color-coded redlines, and accept/reject directly in the document.
- **Estimated Effort:** 6 days | **Priority:** **P1**

#### `ROAD-P1-03`: Wire Commercial E-Signature Adapters (Zoho Sign / DocuSign) & Complete `SignPortalPage`
- **Feature(s):** `ZC-F01`, `ZC-F02`, `ZC-F04`, `ZC-F05`, `ZC-F09`
- **Current Status:** `PARTIALLY IMPLEMENTED`
- **Missing Functionality:** `execution.py:46` hardcodes `SandboxSignatureAdapter`; no Zoho Sign/DocuSign adapter; UI only accepts 1 signer without `signing_order`; `SignPortalPage` ignores `session.fields`; no recurring signing reminders.
- **Required Backend Changes:** Config-driven `SignatureProvider` factory (`sandbox` | `rooman_sign` | `http_esign` | `docusign` | `zoho_sign`); add recurring signing reminder sweep in `enterprise.py` / `runner.py`.
- **Required Frontend Changes:** Multi-signer builder + `signing_order` (`sequential`/`parallel`) selector in `ContractDetailPage.tsx`; render & submit `session.fields` in `SignPortalPage.tsx`.
- **Database/Migration Changes:** `reminder_interval_days` / `last_reminded_at` on `signature_request`.
- **Security Requirements:** HMAC/OAuth webhook verification; fail-closed in production if `sandbox` is selected.
- **Tests Required:** Unit tests with mocked provider HTTP transport + E2E for multi-signer sequential `rooman_sign` flow.
- **Dependencies:** None.
- **Acceptance Criteria:** Multi-signer sequential signing works end-to-end via `rooman_sign` and `WebhookHttpSignatureAdapter`/commercial provider.
- **Estimated Effort:** 6 days | **Priority:** **P1**

#### `ROAD-P1-04`: Expose Backend-Only Features (`auto_renew`, `parallel` Approvals, Template Preview)
- **Feature(s):** `ZC-A15`, `ZC-C04`, `ZC-E04`
- **Current Status:** `BACKEND ONLY`
- **Missing Functionality:** No UI for `auto_renew` / `auto_renew_term_days`, `approval_mode="parallel"`, or `POST /contract-templates/{id}/preview`.
- **Required Backend Changes:** None (already implemented; `ROAD-P0-07` fixes `render_preview` external check).
- **Required Frontend Changes:** Add `auto_renew` + term days to Create/Edit Contract; add `approval_mode` + custom stages builder to Submit Approval modal; add Preview modal to `ContractTemplatesPage.tsx`.
- **Database/Migration Changes:** None.
- **Security Requirements:** Enforce `contract.edit` / `contract.submit` and block external users.
- **Tests Required:** Vitest tests for all 3 UI workflows.
- **Dependencies:** `ROAD-P0-07`.
- **Acceptance Criteria:** All 3 backend-only features are operable end-to-end from the UI.
- **Estimated Effort:** 3 days | **Priority:** **P1**

#### `ROAD-P1-05`: Complete Contract Authoring, Clause Assembly, Metadata & Amendments UI
- **Feature(s):** `ZC-A04`, `ZC-A06`, `ZC-A12`, `ZC-C08`, `ZC-C10`, `ZC-C11`
- **Current Status:** `PARTIALLY IMPLEMENTED`
- **Missing Functionality:** Create form omits `start_on`, `end_on`, `renewal_on`, `notice_days`, `currency`, `clause_library_item_ids`, `parent_contract_id`; `metaForm` doesn't pre-populate; `custom_fields` aren't displayed; `c.clauses` not rendered.
- **Required Backend Changes:** None (APIs already support these fields).
- **Required Frontend Changes:** Expand Create Contract form with dates, currency, clause picker, and "Create Amendment / Sub-Agreement" action from `ContractDetailPage.tsx`; pre-populate `metaForm` and render multi-key `custom_fields` and `c.clauses`.
- **Database/Migration Changes:** None.
- **Security Requirements:** Respect `EDITABLE_STATUSES`.
- **Tests Required:** Vitest + E2E covering amendment creation and clause assembly.
- **Dependencies:** None.
- **Acceptance Criteria:** Full metadata, custom fields, clauses, and amendments are editable and visible in UI.
- **Estimated Effort:** 4 days | **Priority:** **P1**

#### `ROAD-P1-06`: Complete Obligations UI (Owner, File Evidence Upload, Payment/Task Types)
- **Feature(s):** `ZC-G02`, `ZC-G04`, `ZC-G06`, `ZC-G07`, `ZC-G08`
- **Current Status:** `PARTIALLY IMPLEMENTED` / `MISSING`
- **Missing Functionality:** No UI for `owner_id`, `description`, or `POST /obligations/{id}/evidence` upload; no task vs non-task or payment amount fields; no waiver/exception status.
- **Required Backend Changes:** Add `obligation_kind` (`task|non_task|payment`), `amount`, `currency`, and `waived` status to `ContractObligation`.
- **Required Frontend Changes:** Add owner selector, obligation kind, amount, and evidence file upload UI in `ContractDetailPage.tsx`.
- **Database/Migration Changes:** Migration adding `obligation_kind`, `amount`, `currency` to `contract_obligation`.
- **Security Requirements:** Validate evidence upload via `validate_upload` + AV scan.
- **Tests Required:** Integration + Vitest for owner assignment and evidence file upload.
- **Dependencies:** None.
- **Acceptance Criteria:** Users can assign obligation owners, upload evidence files, and track payment/task obligations.
- **Estimated Effort:** 3 days | **Priority:** **P1**

#### `ROAD-P1-07`: Add Approval, Assignment & Escalation Notifications + Full Preferences UI
- **Feature(s):** `ZC-E10`, `ZC-H01`, `ZC-H05`, `ZC-H06`, `ZC-H07`, `ZC-H08`
- **Current Status:** `MISSING` / `PARTIALLY IMPLEMENTED`
- **Missing Functionality:** No notifications on approval assignment/decision or SLA escalation; `ContractsNotificationsPanel` only edits `email_enabled`.
- **Required Backend Changes:** Emit `ContractNotification` + email on stage assignment/decision and signature request; add approval SLA escalation sweep in `enterprise.py` / `runner.py`.
- **Required Frontend Changes:** Expose `in_app_enabled`, `renewal_days_before`, `obligation_days_before`, `approval_reminders` in `ContractsNotificationsPanel`.
- **Database/Migration Changes:** `sla_due_at`, `escalated_at` on `contract_approval`.
- **Security Requirements:** Respect user notification preferences and tenant isolation.
- **Tests Required:** Unit/integration tests for approval notifications, escalation sweep, and preferences UI.
- **Dependencies:** None.
- **Acceptance Criteria:** Approvers and signers receive email + in-app alerts; overdue approvals escalate automatically.
- **Estimated Effort:** 3 days | **Priority:** **P1**

#### `ROAD-P1-08`: Add Collaborator Member Picker, Fill-Fields Mode & Ownership Transfer
- **Feature(s):** `ZC-A09`, `ZC-A10`, `ZC-D05`, `ZC-D06`
- **Current Status:** `PARTIALLY IMPLEMENTED`
- **Missing Functionality:** Collaborator UI uses raw UUIDs and lacks remove/revoke; no ownership transfer endpoint/workflow; no `fill_fields`-restricted UI mode.
- **Required Backend Changes:** Add `DELETE /contracts/{id}/collaborators/{user_id}` and `POST /contracts/{id}/transfer-ownership` (plus bulk transfer on user deactivation).
- **Required Frontend Changes:** Replace UUID inputs with member dropdown; show names/emails; add remove collaborator and transfer ownership UI; restrict `fill_fields` users to custom/merge fields only.
- **Database/Migration Changes:** None.
- **Security Requirements:** Only `contract.edit` / owner / `tenant_admin` can transfer ownership or manage collaborators.
- **Tests Required:** Integration + Vitest tests.
- **Dependencies:** None.
- **Acceptance Criteria:** No raw UUIDs required in collaborator/ownership UIs.
- **Estimated Effort:** 2.5 days | **Priority:** **P1**

#### `ROAD-P1-09`: Add Supporting Attachments, Arbitrary Version Compare & PDF/DOCX Preview
- **Feature(s):** `ZC-B04`, `ZC-B06`, `ZC-B08`, `ZC-B14`
- **Current Status:** `PARTIALLY IMPLEMENTED`
- **Missing Functionality:** Only 1 file per version; compare UI hardcodes `versions[1] -> versions[0]`; no inline PDF viewer.
- **Required Backend Changes:** Add `contract_attachment` table + CRUD endpoints (`GET/POST/DELETE /contracts/{id}/attachments`) with AV scan.
- **Required Frontend Changes:** Add version dropdowns for compare; add inline PDF preview (`<iframe>`/PDF.js); add supporting attachments panel.
- **Database/Migration Changes:** Migration for `contract_attachment` with RLS.
- **Security Requirements:** AV scan + `no-store` headers + `scope_contract`.
- **Tests Required:** Integration + Vitest tests.
- **Dependencies:** None.
- **Acceptance Criteria:** Users can preview PDFs, compare any 2 versions, and attach supporting files.
- **Estimated Effort:** 3 days | **Priority:** **P1**

#### `ROAD-P1-10`: Offline Signature Toggle & Offline Negotiation Status
- **Feature(s):** `ZC-D14`, `ZC-F08`
- **Current Status:** `MISSING` / `PARTIALLY IMPLEMENTED`
- **Missing Functionality:** No workflow to mark a contract signed offline (wet-ink) and upload the executed copy.
- **Required Backend Changes:** Add `POST /contracts/{id}/actions/mark-signed-offline` requiring uploaded executed PDF + `contract.send_for_signature`.
- **Required Frontend Changes:** Add "Record Offline Signature" modal in `ContractDetailPage.tsx`.
- **Database/Migration Changes:** `execution_mode` (`electronic|offline`) on `signature_request`.
- **Security Requirements:** AV scan on uploaded signed PDF + audit event.
- **Tests Required:** Integration + Vitest tests.
- **Dependencies:** None.
- **Acceptance Criteria:** Contracts signed offline transition cleanly to `executed` with stored signed PDF.
- **Estimated Effort:** 2 days | **Priority:** **P1**

#### `ROAD-P1-11`: Draft Contract Deletion & Full Lifecycle Letters UI
- **Feature(s):** `ZC-A16`, `ZC-J09`
- **Current Status:** `PARTIALLY IMPLEMENTED`
- **Missing Functionality:** No `DELETE /contracts/{id}` for draft contracts; UI only generates `renewal?fmt=pdf` letters.
- **Required Backend Changes:** Add `DELETE /contracts/{id}` restricted to `draft` status and `contract.terminate` / `contract.edit`.
- **Required Frontend Changes:** Add Delete Draft button; add Amendment and Termination letter buttons (PDF/DOCX) in `ContractDetailEnterpriseSection.tsx`.
- **Database/Migration Changes:** None.
- **Security Requirements:** Block deletion of non-draft/executed contracts; audit log deletion.
- **Tests Required:** Integration + Vitest tests.
- **Dependencies:** `ROAD-P0-04`.
- **Acceptance Criteria:** Drafts can be deleted; all letter kinds downloadable in PDF and DOCX.
- **Estimated Effort:** 1.5 days | **Priority:** **P1**

#### `ROAD-P1-12`: Contract Repository Advanced Filters UI & Full-Text Search
- **Feature(s):** `ZC-B10`, `ZC-B11`, `ZC-I01`
- **Current Status:** `PARTIALLY IMPLEMENTED`
- **Missing Functionality:** UI omits `vendor_id`, `contract_type`, `expiring_within_days`, `vendor_status_flag` filters; search ignores document body text.
- **Required Backend Changes:** Add PostgreSQL `tsvector` GIN index on `contract_version.body_text` and include in `list_contracts(q=...)`.
- **Required Frontend Changes:** Expose all query filters in `pages.tsx`.
- **Database/Migration Changes:** Migration adding `tsvector` index on `contract_version`.
- **Security Requirements:** Maintain RLS and `scope_contract`.
- **Tests Required:** Integration + Vitest tests.
- **Dependencies:** None.
- **Acceptance Criteria:** Users can filter by type/vendor/expiry and search inside contract body text.
- **Estimated Effort:** 1 day | **Priority:** **P1**

---

### P2 — Advanced Functionality (Analytics, Integrations & Administration)

#### `ROAD-P2-01`: Visual Calendar Grid & Value/TAT Analytics UI
- **Feature(s):** `ZC-I04`, `ZC-I06`, `ZC-I07`, `ZC-I10`, `ZC-I11`, `ZC-J10`
- **Current Status:** `PARTIALLY IMPLEMENTED` / `MISSING`
- **Missing Functionality:** Calendar is a flat `<ul>`; `value_by_currency` not rendered; no approval/negotiation TAT breakdown, user performance report, or automated gain/loss calculation.
- **Required Backend Changes:** Add `/analytics/user-performance` and `/reports/renewals/export`; auto-compute `estimated_value_delta` on renewals/amendments.
- **Required Frontend Changes:** Build month/week calendar grid with date filters and `/contracts/:id` links; render `value_by_currency` charts and TAT/user performance tables.
- **Database/Migration Changes:** None.
- **Security Requirements:** `contract.read`, block `external`.
- **Tests Required:** Integration + Vitest tests.
- **Dependencies:** None.
- **Acceptance Criteria:** Interactive calendar grid and full KPI/value/performance analytics operational.
- **Estimated Effort:** 5 days | **Priority:** **P2**

#### `ROAD-P2-02`: Saved Filters, Custom Views, Custom Reports & Scheduled Exports
- **Feature(s):** `ZC-B12`, `ZC-I02`, `ZC-I12`
- **Current Status:** `MISSING` / `PARTIALLY IMPLEMENTED`
- **Missing Functionality:** No saved repository views, custom report builder, Excel export, or scheduled report emails.
- **Required Backend Changes:** Add `contract_saved_view` and `contract_scheduled_report` tables + worker job for scheduled CSV/XLSX/PDF email delivery.
- **Required Frontend Changes:** Add Save View bar on `pages.tsx` and Custom Report / Schedule modal in `ContractsAnalyticsPanel`.
- **Database/Migration Changes:** Migration for `contract_saved_view` and `contract_scheduled_report` with RLS.
- **Security Requirements:** Tenant-scoped and user-scoped views.
- **Tests Required:** Integration + Vitest tests.
- **Dependencies:** None.
- **Acceptance Criteria:** Users can save views and schedule recurring report exports.
- **Estimated Effort:** 5 days | **Priority:** **P2**

#### `ROAD-P2-03`: Contract Intake Forms (Bridge `forms` -> `contracts`)
- **Feature(s):** `ZC-A05`
- **Current Status:** `MISSING`
- **Missing Functionality:** No intake form mapping to auto-create contract drafts.
- **Required Backend Changes:** Add `contract_intake_mapping` linking a `Form` to a `ContractTemplate` + field mapping; auto-create `Contract` draft on form submission event.
- **Required Frontend Changes:** Admin mapping UI in `ContractTemplatesPage` / `SettingsPage`.
- **Database/Migration Changes:** Migration for `contract_intake_mapping` with RLS.
- **Security Requirements:** Validate mapped fields and enforce tenant isolation.
- **Tests Required:** Integration test for form submission -> draft contract creation.
- **Dependencies:** None.
- **Acceptance Criteria:** Submitting a mapped intake form creates a pre-filled draft contract and notifies owner.
- **Estimated Effort:** 4 days | **Priority:** **P2**

#### `ROAD-P2-04`: Contract Numbering, Departments & Admin Choice Lists
- **Feature(s):** `ZC-A03`, `ZC-A08`, `ZC-J03`, `ZC-J06`
- **Current Status:** `MISSING` / `PARTIALLY IMPLEMENTED`
- **Missing Functionality:** No auto-numbering, departments, or customizable choice lists.
- **Required Backend Changes:** Add `contract_number` sequence generator, `department` field on `Contract`, and tenant choice-list CRUD (`departments`, `contract_types`, `termination_reasons`).
- **Required Frontend Changes:** Admin Choice Lists & Numbering panel in `SettingsPage.tsx`.
- **Database/Migration Changes:** Migration for `contract_choice_list`, `contract.contract_number`, `contract.department`.
- **Security Requirements:** `tenant.admin` required for choice list edits.
- **Tests Required:** Integration + Vitest tests.
- **Dependencies:** None.
- **Acceptance Criteria:** Contracts get sequential numbers (e.g. `CNT-2026-0001`) and customizable departments/types.
- **Estimated Effort:** 4 days | **Priority:** **P2**

#### `ROAD-P2-05`: Contracts Webhooks & External REST API Scopes
- **Feature(s):** `ZC-K05`, `ZC-K06`
- **Current Status:** `MISSING` / `PARTIALLY IMPLEMENTED`
- **Missing Functionality:** `platform/integrations` does not expose `/contracts` API-key endpoints or receive contract webhook events.
- **Required Backend Changes:** Call `dispatch_integration_webhooks` from `contracts/events.py`; expose `contracts.read` / `contracts.write` API-key routes in `integrations_router.py`.
- **Required Frontend Changes:** Add Contracts webhook events to Integrations settings UI.
- **Database/Migration Changes:** None.
- **Security Requirements:** HMAC-signed webhook deliveries + scoped API keys.
- **Tests Required:** Integration test for API-key `/contracts` access and webhook delivery.
- **Dependencies:** None.
- **Acceptance Criteria:** External systems can query contracts via API key and receive signed lifecycle webhooks.
- **Estimated Effort:** 4 days | **Priority:** **P2**

#### `ROAD-P2-06`: Configurable Multi-Stage & Conditional Approval Workflow Builder
- **Feature(s):** `ZC-E01`, `ZC-E02`, `ZC-E09`
- **Current Status:** `PARTIALLY IMPLEMENTED`
- **Missing Functionality:** No UI to build custom approval rules by contract type, value, or department.
- **Required Backend Changes:** Add `contract_approval_rule` model and rule evaluator in `service.py`.
- **Required Frontend Changes:** Visual Approval Rule Builder in `SettingsPage.tsx`.
- **Database/Migration Changes:** Migration for `contract_approval_rule` with RLS.
- **Security Requirements:** `tenant.admin` required; preserve `four_eyes` invariant.
- **Tests Required:** Unit + integration tests for conditional routing.
- **Dependencies:** `ROAD-P2-04`.
- **Acceptance Criteria:** Admins can configure conditional approval chains per contract type/department/value.
- **Estimated Effort:** 4 days | **Priority:** **P2**

#### `ROAD-P2-07`: External Integrations (CRM, Cloud Storage, Calendar Sync)
- **Feature(s):** `ZC-K02`, `ZC-K03`, `ZC-K04`
- **Current Status:** `MISSING`
- **Missing Functionality:** No CRM, Google Drive/SharePoint, or iCal/Google Calendar sync.
- **Required Backend Changes:** Add `GET /contracts/calendar.ics` feed; build connector adapters for CRM (Zoho CRM/Salesforce) and Cloud Storage.
- **Required Frontend Changes:** Integration connection settings UI.
- **Database/Migration Changes:** `integration_connection` config records (secrets in Vault).
- **Security Requirements:** OAuth tokens stored encrypted in Vault.
- **Tests Required:** Unit tests with mocked provider HTTP responses.
- **Dependencies:** `ROAD-P2-05`.
- **Acceptance Criteria:** iCal feed and at least one CRM + Cloud Storage connector operational.
- **Estimated Effort:** 5 days | **Priority:** **P2**

#### `ROAD-P2-08`: Live Retention Purge UI & Counterparty PII Export Controls
- **Feature(s):** `ZC-M08`, `ZC-M09`
- **Current Status:** `PARTIALLY IMPLEMENTED` / `MISSING`
- **Missing Functionality:** Retention UI only runs `dry_run: true`; no PII field classification or non-admin export restriction.
- **Required Backend Changes:** Add `pii_fields` classification & `restrict_counterparty_export` tenant setting; enforce in report/counterparty exports.
- **Required Frontend Changes:** Add configurable retention purge confirmation modal (with `privacy.retention.manage` guard) and PII export toggle in `SettingsPage.tsx`.
- **Database/Migration Changes:** Tenant setting columns.
- **Security Requirements:** Require `human` principal + step-up/confirmation for live purge; honor `LegalHold`.
- **Tests Required:** Integration tests for live purge and PII export blocking.
- **Dependencies:** None.
- **Acceptance Criteria:** Authorized privacy officers can execute retention purges and mask/restrict PII exports.
- **Estimated Effort:** 3 days | **Priority:** **P2**

---

### P3 — Enhancements (AI Execution, Interactive Q&A, MS Word & In-Person Signing)

#### `ROAD-P3-01`: Wire `trust_ai` Worker Consumer & Live `ApprovedCloudProvider` Transport
- **Feature(s):** `ZC-L02`, `ZC-L03`, `ZC-L04`, `ZC-L05`, `ZC-L07`, `ZC-L09`
- **Current Status:** `PARTIALLY IMPLEMENTED`
- **Missing Functionality:** `AIGateway.execute_job()` is never called by `workers/runner.py`; `ApprovedCloudProvider` lacks live HTTP transport and uses `https://api.cloud.invalid`.
- **Required Backend Changes:** Register `trust.ai` (`ai.job.requested`) RabbitMQ consumer in `workers/runner.py` calling `AIGateway.execute_job()`; implement live OpenAI/Anthropic/Gemini `httpx` transport in `ApprovedCloudProvider` with Vault-backed API key.
- **Required Frontend Changes:** Add AI analysis trigger buttons (`Summarize`, `Extract Obligations`, `Risk Summary`, `Compare`) directly on `ContractDetailPage.tsx`.
- **Database/Migration Changes:** None.
- **Security Requirements:** Enforce 5-factor routing policy, PII redaction/DLP, and human-in-the-loop review before applying AI outputs.
- **Tests Required:** Integration test with worker execution + mocked cloud HTTP transport.
- **Dependencies:** None.
- **Acceptance Criteria:** Submitting an AI job from `ContractDetailPage` executes asynchronously via worker and surfaces grounded results for review.
- **Estimated Effort:** 6 days | **Priority:** **P3**

#### `ROAD-P3-02`: Upgrade AI Drafting, Clause Recommendations & Simplification to Live LLM
- **Feature(s):** `ZC-L01`, `ZC-L06`, `ZC-L08`
- **Current Status:** `PARTIALLY IMPLEMENTED`
- **Missing Functionality:** Currently deterministic template/keyword/dictionary helpers.
- **Required Backend Changes:** Route `ai_draft_contract`, `ai_recommend_clauses`, and `ai_simplify_language` through `AIGateway` when LLM provider is configured, with deterministic fallback.
- **Required Frontend Changes:** Streaming/loading states and accept-into-editor actions.
- **Database/Migration Changes:** None.
- **Security Requirements:** Quota enforcement + audit logging.
- **Tests Required:** Unit + integration tests.
- **Dependencies:** `ROAD-P3-01`.
- **Acceptance Criteria:** Live LLM powers drafting, clause recommendations, and plain-language simplification.
- **Estimated Effort:** 4 days | **Priority:** **P3**

#### `ROAD-P3-03`: AI Interactive Contract Q&A
- **Feature(s):** `ZC-L10`
- **Current Status:** `MISSING`
- **Missing Functionality:** No conversational Q&A against contract text.
- **Required Backend Changes:** Add `contract_qa` task in `trust_ai/tasks.py` with document chunk retrieval and grounded citations.
- **Required Frontend Changes:** Add "Ask AI about this contract" side panel in `ContractDetailPage.tsx`.
- **Database/Migration Changes:** Optional `contract_ai_qa_message` table.
- **Security Requirements:** Strict tenant/document authorization (`authorize_and_summarize_contract`).
- **Tests Required:** Unit + integration tests.
- **Dependencies:** `ROAD-P3-01`.
- **Acceptance Criteria:** Users can ask natural-language questions and receive citation-grounded answers.
- **Estimated Effort:** 5 days | **Priority:** **P3**

#### `ROAD-P3-04`: In-Person Signing Workflow
- **Feature(s):** `ZC-F07`
- **Current Status:** `MISSING`
- **Missing Functionality:** No kiosk/in-person signing mode.
- **Required Backend Changes:** Add `in_person` signer mode in `platform/sign/service.py` with host-assisted session handoff and audit trail.
- **Required Frontend Changes:** Host-to-signer handoff mode in `SignPortalPage.tsx`.
- **Database/Migration Changes:** `signing_channel` (`remote|in_person`) on `sign_signer`.
- **Security Requirements:** Host authentication + explicit signer consent + IP/timestamp audit.
- **Tests Required:** Integration + E2E tests.
- **Dependencies:** `ROAD-P1-03`.
- **Acceptance Criteria:** In-person signing completes and generates Certificate of Completion.
- **Estimated Effort:** 4 days | **Priority:** **P3**

#### `ROAD-P3-05`: Microsoft Word Add-In / Desktop Sync
- **Feature(s):** `ZC-C13`
- **Current Status:** `MISSING`
- **Missing Functionality:** No Office.js Word add-in for live authoring/redlining in MS Word.
- **Required Backend Changes:** OAuth-authenticated Word add-in sync endpoints for clauses, comments, and version check-in/check-out.
- **Required Frontend Changes:** Separate Office.js taskpane web app (`apps/word-addin`).
- **Database/Migration Changes:** Document lock / check-out metadata on `contract_version`.
- **Security Requirements:** OAuth2 PKCE + tenant-scoped token validation.
- **Tests Required:** Unit + manifest validation tests.
- **Dependencies:** None.
- **Acceptance Criteria:** Users can open, edit, and check in contracts from Microsoft Word desktop.
- **Estimated Effort:** 10 days | **Priority:** **P3**

#### `ROAD-P3-06`: Expand Predefined Template Library (4 -> 14 Standard Templates)
- **Feature(s):** `ZC-C01` (content parity)
- **Current Status:** `FULLY IMPLEMENTED` (4 templates)
- **Missing Functionality:** Zoho Contracts includes 14 standard templates; Rooman Trust seeds 4.
- **Required Backend Changes:** Add 10 additional vetted templates to `PREDEFINED_TEMPLATES` in `documents.py`.
- **Required Frontend Changes:** None.
- **Database/Migration Changes:** None.
- **Security Requirements:** None.
- **Tests Required:** Update `test_contracts_documents.py` seed count assertions.
- **Dependencies:** None.
- **Acceptance Criteria:** 14 standard templates available via `seed-predefined`.
- **Estimated Effort:** 3 days | **Priority:** **P3**
