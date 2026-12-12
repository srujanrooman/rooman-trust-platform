# Rooman Trust vs Zoho Contracts — Complete Implementation Audit

**Repository:** `rooman-trust-platform`  
**Branch:** `main`  
**Verified Commit:** `7713b1a` (`release: prepare Rooman Trust v1.0.0-rc1`)  
**Audit Date:** 2026-12-06  
**Scope:** Implementation-only audit of `backend/src/trust/modules/contracts/`, `backend/src/trust/modules/trust_ai/`, `backend/migrations/versions/20261205_0004_contracts.py`, `backend/src/trust/workers/runner.py`, `apps/web/src/modules/contracts/`, and unit/integration/E2E test suites.

---

## 1. Executive Summary

Rooman Trust (`7713b1a`) implements a **security-hardened, multi-tenant contract lifecycle foundation** covering custom templates, clause library, immutable text/PDF versioning, sequential multi-stage approvals with four-eyes checks, sandbox digital signatures with HMAC webhooks and execution evidence, manual obligations, renewals/terminations, deterministic rule-based analysis, and PostgreSQL Row-Level Security (RLS).

However, compared against **Zoho Contracts' 92 audited capabilities** across 11 functional areas (A–K), Rooman Trust is **not yet at parity** with Zoho Contracts' authoring, redlining, external negotiation, live e-signature, automated lifecycle/obligation scheduling, or reporting capabilities.

### Completion Formula & Counts
- **Total Audited Features:** `92` (Sections A–K)
- **IMPLEMENTED:** `26`
- **PARTIAL:** `30`
- **MISSING:** `36`
- **NEEDS VERIFICATION:** `0` *(all areas were directly inspected in source code, migrations, and tests)*

$$\text{Completion Percentage} = \frac{\text{IMPLEMENTED}}{\text{Total Audited Features}} = \frac{26}{92} = 28.26\%$$

*(Neither `PARTIAL` nor `MISSING` features are excluded from the denominator.)*

---

## 2. Complete Feature Comparison (92 Capabilities)

### A. Contract Creation and Authoring (8 Features)

| # | Feature | Status | Backend File & Endpoint | DB Model / Table | Frontend Page / Component | Relevant Test File | Specific Missing Functionality |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Predefined templates | `MISSING` | None (`templates.py` only manages tenant-created templates) | `contract_template` (no system seed) | `ContractTemplatesPage.tsx` | None | No built-in/system predefined contract templates are seeded |
| 2 | Custom templates | `IMPLEMENTED` | `contracts/templates.py`, `router.py` (`GET/POST /api/v1/contract-templates`, `approve`, `retire`) | `ContractTemplate` (`contract_template`) | `ContractTemplatesPage.tsx` | `test_contracts.py`, `pages.test.tsx`, `vendor-to-contract.spec.ts` | None |
| 3 | Template builder | `PARTIAL` | `contracts/_common.py:render_template`, `service.py:create_contract` | `ContractTemplate.body_template` | `ContractTemplatesPage.tsx` (plain `<textarea>`) | `test_contract_rules.py` | Only plain `{{key}}` substitution for 7 fixed keys; no visual/conditional/field-mapping builder |
| 4 | Word document import | `MISSING` | `shared/files.py:validate_upload` (`application/pdf`, `text/plain` only) | `ContractVersion.document_storage_key` | `ContractDetailPage.tsx` | `test_contracts.py` | DOCX uploads are rejected (`415 UnsupportedMedia`); no `.docx` parser/importer |
| 5 | Built-in document editor | `PARTIAL` | `contracts/router.py` (`POST /versions`, `POST /clauses`) | `ContractVersion.body_text`, `ContractClause` | `ContractDetailPage.tsx` (`<textarea>`, `<pre>`) | `test_contracts.py` | Plain text only; no rich-text / WYSIWYG document editor |
| 6 | Document assembly | `PARTIAL` | `contracts/service.py` (`create_contract`, `create_version` with `template_id` & `clause_library_item_ids`) | `ContractVersion`, `ContractClause` | `pages.tsx` (template `<Select>` only) | `test_contracts.py` | Frontend Create Contract form lacks `clause_library_item_ids` picker; no DOCX/PDF assembly |
| 7 | Clause library | `IMPLEMENTED` | `contracts/templates.py`, `router.py` (`GET/POST /api/v1/clause-library`, `approve`, `retire`) | `ClauseLibraryItem` (`clause_library_item`) | `ContractTemplatesPage.tsx` | `test_contracts.py`, `pages.test.tsx` | None |
| 8 | Contract metadata & custom fields | `PARTIAL` | `contracts/service.py`, `router.py` (`POST/PUT /api/v1/contracts`) | `Contract`, `ContractParty` | `pages.tsx`, `ContractDetailPage.tsx` | `test_contracts.py` | Fixed schema only (no custom fields/JSONB); UI omits `start_on`, `end_on`, `renewal_on`, `notice_days`, currency, and metadata edit form |

### B. AI Contract Intelligence (9 Features)

| # | Feature | Status | Backend File & Endpoint | DB Model / Table | Frontend Page / Component | Relevant Test File | Specific Missing Functionality |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 9 | AI contract drafting | `MISSING` | None | None | None | None | No generative drafting task or endpoint |
| 10 | Missing clause detection | `PARTIAL` | `contracts/analysis.py` (`RuleBasedContractAnalyzer`), `trust_ai/tasks.py` (`contract_clause_identification`) | `ContractAiSuggestion`, `AiResult` | `ContractDetailPage.tsx` (rule-based suggestions), `/ai-review` | `test_contract_rules.py`, `test_contracts_ai.py` | Deterministic keyword rules / `DeterministicRuleProvider` only; no live LLM provider |
| 11 | Clause recommendations | `MISSING` | None | None | None | None | No AI recommendation of alternative or fallback clauses |
| 12 | Legal language simplification | `MISSING` | None | None | None | None | No plain-language rewrite/simplification task |
| 13 | Contract risk identification | `PARTIAL` | `contracts/analysis.py` (`RuleBasedContractAnalyzer`), `trust_ai/tasks.py` (`contract_risk_summary`) | `ContractAiSuggestion`, `AiResult` | `ContractDetailPage.tsx`, `/ai-review` | `test_contract_rules.py`, `test_contracts_ai.py` | Hardcoded 4-phrase check + `DeterministicRuleProvider`; no live LLM; `contract_risk_summary` not triggered from `ContractDetailPage` |
| 14 | Obligation extraction | `PARTIAL` | `trust_ai/tasks.py` (`contract_obligation_extraction`), `router.py` (`/api/v1/ai/jobs`) | `AiJob`, `AiResult` | `/ai-review` only | `test_contracts_ai.py` | Advisory-only (does not create `ContractObligation` rows); no live LLM; no `ContractDetailPage` trigger |
| 15 | Contract summarisation | `PARTIAL` | `trust_ai/tasks.py` (`contract_summary`), `router.py` (`/api/v1/ai/jobs`) | `AiJob`, `AiResult` | `/ai-review` only | `test_contracts_ai.py` | No live LLM; no `ContractDetailPage` trigger or inline summary card |
| 16 | Contract version comparison (AI) | `PARTIAL` | `trust_ai/tasks.py` (`contract_comparison`), `contracts/ai_adapter.py` | `AiJob`, `AiResult` | `/ai-review` only | `test_contracts_ai.py` | Compares against template/clause baseline via `DeterministicRuleProvider`; no live LLM or arbitrary 2-version AI semantic diff |
| 17 | Non-standard clause identification | `PARTIAL` | `trust_ai/tasks.py` (`ContractClauseIdentificationFinding.kind="non_standard_clause"`) | `AiResult` | `/ai-review` only | `test_contracts_ai.py` | `DeterministicRuleProvider` only; no live LLM |

### C. Collaboration and Review (8 Features)

| # | Feature | Status | Backend File & Endpoint | DB Model / Table | Frontend Page / Component | Relevant Test File | Specific Missing Functionality |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 18 | Internal collaboration | `PARTIAL` | `contracts/service.py` (`add_comment`, `resolve_comment`, `transition`) | `ContractComment`, `AuditEvent` | `ContractDetailPage.tsx` | `test_contracts.py` | No @mentions, comment threads, or real-time collaboration |
| 19 | Co-authoring | `MISSING` | None | None | None | None | No concurrent/real-time multi-user editing |
| 20 | Comments and replies | `PARTIAL` | `contracts/router.py` (`GET/POST /comments`, `POST /comments/{id}/resolve`) | `ContractComment` (`contract_comment`) | `ContractDetailPage.tsx` (flat list + add form) | `test_contracts.py` | No threaded replies; `ContractDetailPage.tsx` lacks a `"Resolve"` button |
| 21 | Track changes | `MISSING` | `contracts/service.py:compare_versions` (`difflib.unified_diff` only) | None | `ContractDetailPage.tsx` (`<pre>` diff) | `test_contracts.py` | No inline edit-time track changes |
| 22 | Redlining | `MISSING` | None | None | None | None | No inline redlining / accept-reject proposed edits |
| 23 | Reviewer permissions | `IMPLEMENTED` | `authorization/catalogue.py` (`contract.read/edit/submit/approve`), `contracts/service.py` | `Permission`, `RolePermission` | `pages.tsx`, `ContractDetailPage.tsx` | `test_contract_rules.py`, `test_contracts.py`, `pages.test.tsx` | None |
| 24 | Fill-fields permissions | `MISSING` | None | None | None | None | No field-level or fill-only permissions |
| 25 | Review history | `PARTIAL` | `platform/audit/service.py` (`audit_event` logs transitions & approvals) | `AuditEvent`, `ContractApproval` | `ContractDetailPage.tsx` (shows approvals only) | `test_contracts.py` | No dedicated review-history timeline view in `ContractDetailPage.tsx` |

### D. Approval Workflows (7 Features)

| # | Feature | Status | Backend File & Endpoint | DB Model / Table | Frontend Page / Component | Relevant Test File | Specific Missing Functionality |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 26 | Sequential approvals | `IMPLEMENTED` | `contracts/service.py` (`submit-approval`, `approve_stage`) | `ContractApproval` (`contract_approval`) | `ContractDetailPage.tsx` | `test_contracts.py`, `pages.test.tsx`, `vendor-to-contract.spec.ts` | None |
| 27 | Parallel approvals | `MISSING` | None (`stage_no` is strictly sequential) | `ContractApproval` | None | None | No parallel/any-of approval stage execution |
| 28 | Multiple approvers | `IMPLEMENTED` | `contracts/service.py` (`DISTINCT_APPROVER_REQUIRED`, multi-stage) | `ContractApproval` | `ContractDetailPage.tsx` | `test_contracts.py` | None |
| 29 | Approve/reject actions | `IMPLEMENTED` | `contracts/router.py` (`POST /api/v1/contracts/{id}/approve`) | `ContractApproval`, `Contract` | `ContractDetailPage.tsx` | `test_contracts.py`, `pages.test.tsx`, `vendor-to-contract.spec.ts` | None |
| 30 | Approval comments | `IMPLEMENTED` | `contracts/service.py:approve_stage` (`comment` mandatory on reject) | `ContractApproval.comment` | `ContractDetailPage.tsx` | `test_contracts.py` | None |
| 31 | Delegation | `MISSING` | None | None | None | None | No approver delegation or out-of-office reassignment |
| 32 | Configurable approval rules | `PARTIAL` | `tenancy/router.py` (`PUT /tenants/current/settings`), `contracts/service.py` (`default_stages_for_value`, custom `stages`) | `Tenant.contract_four_eyes`, `Tenant.contract_approval_threshold` | None (UI `/settings` is `ModulePlaceholder`) | `test_contract_rules.py`, `test_contracts.py` | No frontend UI to configure tenant approval rules or build custom stage chains |

### E. External Negotiation (9 Features)

| # | Feature | Status | Backend File & Endpoint | DB Model / Table | Frontend Page / Component | Relevant Test File | Specific Missing Functionality |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 33 | Secure counterparty sharing | `PARTIAL` | `contracts/_common.py:scope_contract` (`VENDOR_VISIBLE_STATUSES` for `external_vendor`) | `Contract.vendor_id` | `pages.tsx`, `ContractDetailPage.tsx` | `test_contracts.py`, `vendor-to-contract.spec.ts` | Requires full vendor user account; no per-contract external share links |
| 34 | Password-protected access | `MISSING` | None | None | None | None | No password-protected external share links |
| 35 | External reviewer access | `PARTIAL` | `authorization/catalogue.py` (`external_vendor` has `contract.read` only) | `RolePermission` | `ContractDetailPage.tsx` | `test_contracts.py`, `pages.test.tsx` | Read-only on post-approval statuses; cannot review/comment/edit pre-approval |
| 36 | Counterparty comments | `MISSING` | `contracts/service.py` (`403` for `external` on `list_comments`/`add_comment`) | None | Hidden for `external_vendor` | `test_contracts.py` | Explicitly blocked for external users |
| 37 | Counterparty editing | `MISSING` | `authorization/catalogue.py` (no `contract.edit` for `external_vendor`) | None | Hidden for `external_vendor` | `test_contracts.py` | External users cannot edit or propose text changes |
| 38 | Negotiation rounds | `MISSING` | None | None | None | None | No negotiation round tracking |
| 39 | Version comparison (external) | `MISSING` | `contracts/service.py` (`403` for `external` on `compare_versions`) | None | Hidden for `external_vendor` | `test_contracts.py` | Explicitly blocked for external users |
| 40 | Negotiation summaries | `MISSING` | None | None | None | None | No negotiation summary generation |
| 41 | Accept/reject proposed changes | `MISSING` | None | None | None | None | No counterparty redline accept/reject workflow |

### F. Digital Signatures (9 Features)

| # | Feature | Status | Backend File & Endpoint | DB Model / Table | Frontend Page / Component | Relevant Test File | Specific Missing Functionality |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 42 | Electronic signature integration | `PARTIAL` | `contracts/signature.py` (`SignatureProvider`, `SandboxSignatureAdapter`), `router.py` (`/send-for-signature`, `/signature-webhooks/{provider}`) | `SignatureRequest` (`signature_request`) | `ContractDetailPage.tsx` | `test_contract_rules.py`, `test_contracts.py`, `vendor-to-contract.spec.ts` | Sandbox adapter only; no live third-party e-sign provider (Zoho Sign / DocuSign / Adobe Sign) |
| 43 | Multiple signers | `IMPLEMENTED` | `contracts/execution.py` (`send_for_signature`, `handle_signature_webhook`) | `SignatureRequest.signers` (JSONB) | `ContractDetailPage.tsx` | `test_contracts.py` | None |
| 44 | Signer ordering | `MISSING` | `contracts/execution.py` (unordered `signers` list) | `SignatureRequest.signers` | `ContractDetailPage.tsx` | None | No sequential signer order enforcement |
| 45 | Organization & counterparty signers | `PARTIAL` | `contracts/execution.py` (free-text `role` string on signer) | `SignatureRequest.signers`, `ContractParty` | `ContractDetailPage.tsx` (1 signer input) | `test_contracts.py` | No structural distinction/validation of org vs counterparty signer; UI form only takes 1 signer |
| 46 | Witnesses | `MISSING` | None | None | None | None | No witness role or witness signing flow |
| 47 | Signature status tracking | `IMPLEMENTED` | `contracts/execution.py`, `router.py` (`/signature-webhooks/{provider}`) | `SignatureRequest.status`, `Contract.status` | `ContractDetailPage.tsx` | `test_contracts.py`, `vendor-to-contract.spec.ts` | None |
| 48 | Signature notifications | `MISSING` | `contracts/execution.py` (emits outbox event only) | None | None | None | No email/notification dispatched to signers on `send_for_signature` |
| 49 | Signed document storage | `PARTIAL` | `contracts/execution.py:build_evidence_document` | `SignatureRequest.evidence_storage_key` | `ContractDetailPage.tsx` | `test_contracts.py` | Stores plain-text execution evidence certificate only, not a cryptographically signed PDF/DOCX |
| 50 | Signature evidence & audit trail | `IMPLEMENTED` | `contracts/execution.py`, `router.py` (`GET /signature-evidence`) | `SignatureRequest`, `AuditEvent` | `ContractDetailPage.tsx` (`Download execution evidence`) | `test_contracts.py`, `vendor-to-contract.spec.ts` | None |

### G. Repository and Document Management (8 Features)

| # | Feature | Status | Backend File & Endpoint | DB Model / Table | Frontend Page / Component | Relevant Test File | Specific Missing Functionality |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 51 | Central contract repository | `IMPLEMENTED` | `contracts/router.py` (`GET /api/v1/contracts`) | `Contract` (`contract`) | `pages.tsx` (`ContractsPage`) | `test_contracts.py`, `pages.test.tsx` | None |
| 52 | Search and filtering | `IMPLEMENTED` | `contracts/service.py:list_contracts` (`q`, `status`, `vendor_id`, `contract_type`, `expiring_within_days`, `vendor_status_flag`) | `Contract` | `pages.tsx` (search + status filter) | `test_contracts.py` | None |
| 53 | Contract categorization | `IMPLEMENTED` | `contracts/catalogue.py` (`CONTRACT_TYPES`) | `Contract.contract_type` | `pages.tsx` | `test_contracts.py` | None |
| 54 | Contract ownership | `PARTIAL` | `contracts/service.py:create_contract` (`owner_id`) | `Contract.owner_id` | Not shown in `pages.tsx` or `ContractDetailPage.tsx` | `test_contracts.py` | No ownership reassignment endpoint and no owner display/filter in UI |
| 55 | Document version history | `IMPLEMENTED` | `contracts/router.py` (`POST /versions`, `GET /contracts/{id}`) | `ContractVersion` (`contract_version`) | `ContractDetailPage.tsx` | `test_contracts.py` | None |
| 56 | Version comparison | `IMPLEMENTED` | `contracts/router.py` (`GET /versions/compare`) | `ContractVersion` | `ContractDetailPage.tsx` (compares latest 2 versions) | `test_contracts.py` | UI hardcodes comparing `versions[1] -> versions[0]` (API supports arbitrary versions) |
| 57 | Restore previous versions | `MISSING` | None | None | None | None | No endpoint or UI action to restore/promote an older version |
| 58 | Contract activity history | `PARTIAL` | `platform/audit/service.py` (`audit_event`) | `AuditEvent` | Dashboard shows tenant-wide activity only | `test_contracts.py` | `ContractDetailPage.tsx` does not display contract-scoped audit/activity history |

### H. Obligation Management (9 Features)

| # | Feature | Status | Backend File & Endpoint | DB Model / Table | Frontend Page / Component | Relevant Test File | Specific Missing Functionality |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 59 | AI obligation extraction | `PARTIAL` | `trust_ai/tasks.py` (`contract_obligation_extraction`) | `AiJob`, `AiResult` | `/ai-review` only | `test_contracts_ai.py` | Advisory-only; no live LLM; does not populate `ContractObligation` |
| 60 | Manual obligation creation | `IMPLEMENTED` | `contracts/router.py` (`POST /obligations`) | `ContractObligation` (`contract_obligation`) | `ContractDetailPage.tsx` | `test_contracts.py` | None |
| 61 | Obligation ownership | `PARTIAL` | `contracts/execution.py` (`owner_id` defaults to creator) | `ContractObligation.owner_id` | Not shown/editable in `ContractDetailPage.tsx` | `test_contracts.py` | No UI owner selector or owner display |
| 62 | One-time obligations | `IMPLEMENTED` | `contracts/execution.py` (`recurrence="once"`) | `ContractObligation` | `ContractDetailPage.tsx` | `test_contracts.py` | None |
| 63 | Recurring obligations | `PARTIAL` | `contracts/models.py` (`recurrence` in `once|monthly|quarterly|annual`) | `ContractObligation.recurrence` | `ContractDetailPage.tsx` | `test_contracts.py` | Completing a recurring obligation does not auto-generate the next occurrence; no scheduler |
| 64 | Due dates | `IMPLEMENTED` | `contracts/execution.py` (`due_on`) | `ContractObligation.due_on` | `ContractDetailPage.tsx` | `test_contracts.py` | None |
| 65 | Reminders | `PARTIAL` | `contracts/router.py` (`POST /obligations/{id}/remind` + `ctx.mailer.send`) | `ContractObligation.reminder_sent_at` | `ContractDetailPage.tsx` (`Send reminder`) | `test_contracts.py` | Manual trigger only; no automated scheduled background reminder worker |
| 66 | Overdue tracking | `PARTIAL` | `contracts/execution.py:_obligation_view`, `service.py:dashboard` | Computed dynamically (`due_on < today`) | `ContractDetailPage.tsx` | `test_contracts.py` | Computed on read only; no automated overdue worker/escalation |
| 67 | Obligation reports | `MISSING` | `service.py:dashboard` (aggregate counts only) | None | `pages.tsx` (`open_obligations` `StatCard`) | `test_contracts.py` | No detailed or exportable obligation reports |

### I. Contract Lifecycle (8 Features)

| # | Feature | Status | Backend File & Endpoint | DB Model / Table | Frontend Page / Component | Relevant Test File | Specific Missing Functionality |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 68 | Amendments | `PARTIAL` | `contracts/service.py:create_contract` (`parent_contract_id`, `relationship_kind="amendment"`) | `Contract.parent_contract_id`, `relationship_kind` | `ContractDetailPage.tsx` (badge only) | `test_contracts.py` | No UI to create an amendment from a contract; `amendments_and_renewals` not rendered in `ContractDetailPage.tsx` |
| 69 | Renewals | `IMPLEMENTED` | `contracts/router.py` (`actions/renew`, `actions/complete-renewal`) | `Contract.relationship_kind`, `status="renewing"` | `ContractDetailPage.tsx` (`Start renewal`, `Complete renewal`) | `test_contracts.py` | None |
| 70 | Extensions | `MISSING` | None | None | None | None | No extension relationship kind or term-extension workflow |
| 71 | Terminations | `IMPLEMENTED` | `contracts/router.py` (`actions/terminate`) | `Contract.status="terminated"` | `ContractDetailPage.tsx` (`Terminate`) | `test_contracts.py` | None |
| 72 | Automatic renewal rules | `MISSING` | None | None | None | None | No auto-renewal flag or background renewal job |
| 73 | Renewal reminders | `MISSING` | `Contract.renewal_on`, `notice_days` (unused by workers) | `Contract.renewal_on`, `notice_days` | None | None | No automated renewal reminder worker or notification |
| 74 | Amendment/renewal letter templates | `MISSING` | None | None | None | None | No smart letter templates or generator |
| 75 | Contract gain/loss calculation | `MISSING` | None | None | None | None | No financial gain/loss or variance calculation |

### J. Dashboard and Analytics (10 Features)

| # | Feature | Status | Backend File & Endpoint | DB Model / Table | Frontend Page / Component | Relevant Test File | Specific Missing Functionality |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 76 | Contract overview dashboard | `IMPLEMENTED` | `contracts/router.py` (`GET /api/v1/contracts/dashboard`) | `Contract`, `ContractObligation` | `pages.tsx` (4 `StatCard`s) | `test_contracts.py`, `pages.test.tsx` | None |
| 77 | Contract KPIs | `PARTIAL` | `contracts/service.py:dashboard` | `Contract`, `ContractObligation` | `pages.tsx` | `test_contracts.py` | Counts only (`awaiting_approval`, `out_for_signature`, `expiring_within_30_days`, `open_obligations`, `overdue_obligations`); no value/cycle-time/renewal KPIs |
| 78 | Contract milestone reports | `MISSING` | None | None | None | None | Not implemented |
| 79 | Performance reports | `MISSING` | None | None | None | None | Not implemented |
| 80 | Clause reports | `MISSING` | None | None | None | None | Not implemented |
| 81 | Obligation reports (analytics) | `MISSING` | None | None | None | None | Not implemented (beyond 2 dashboard counts) |
| 82 | Counterparty reports | `MISSING` | None | None | None | None | Not implemented |
| 83 | User performance reports | `MISSING` | None | None | None | None | Not implemented |
| 84 | Calendar view | `MISSING` | None | None | None | None | No calendar UI for expirations/renewals/obligations |
| 85 | Exportable reports | `MISSING` | None | None | None | None | No CSV/PDF/Excel report export |

### K. Security and Administration (7 Features)

| # | Feature | Status | Backend File & Endpoint | DB Model / Table | Frontend Page / Component | Relevant Test File | Specific Missing Functionality |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 86 | Contract-specific roles & permissions | `IMPLEMENTED` | `authorization/catalogue.py` (`contract.*`, `contract_approver`), `contracts/service.py` | `Permission`, `Role`, `RolePermission` | `pages.tsx`, `ContractDetailPage.tsx` | `test_contract_rules.py`, `test_contracts.py`, `pages.test.tsx` | None |
| 87 | Tenant isolation | `IMPLEMENTED` | `shared/db.py` (`tenant_session`), `0004` RLS policies | All 12 contract tables (`FORCE ROW LEVEL SECURITY`) | Scoped via authenticated API | `test_contracts.py` (`test_cross_tenant_isolation_api_and_rls_on_all_contract_tables`) | None |
| 88 | External access restrictions | `IMPLEMENTED` | `contracts/_common.py:scope_contract`, `service.py` | `Contract`, `RolePermission` | `pages.tsx`, `ContractDetailPage.tsx` | `test_contracts.py`, `pages.test.tsx`, `vendor-to-contract.spec.ts` | None |
| 89 | Contract audit trail | `IMPLEMENTED` | `platform/audit/service.py`, `contracts/service.py`, `execution.py` | `AuditEvent` (`audit_event`) | Dashboard recent activity | `test_contracts.py` | *(Bug note: `service.py` lines 732 & 768 swap `event_type` & `correlation_id` in `emit_event` for `document.invalidated`)* |
| 90 | Download/access logs | `IMPLEMENTED` | `contracts/service.py:download_version_document`, `execution.py:download_signature_evidence` | `AuditEvent` | `ContractDetailPage.tsx` | `test_contracts.py` | None |
| 91 | Data retention | `PARTIAL` | `privacy_compliance/retention.py` (general retention rules only) | `RetentionRule` | `/compliance/retention` | `test_privacy_retention.py` | No contract-specific retention or automated contract archival/purge hook |
| 92 | Secure document sharing | `PARTIAL` | `contracts/service.py` (`no-store` download + AV scan gating) | `ContractVersion` | `ContractDetailPage.tsx` | `test_contracts.py` | Authenticated internal/vendor download only; no expiring or password-protected external share links |

---

## 3. Summary Lists by Status

- **Implemented (26):** #2 Custom templates, #7 Clause library, #23 Reviewer permissions, #26 Sequential approvals, #28 Multiple approvers, #29 Approve/reject actions, #30 Approval comments, #43 Multiple signers, #47 Signature status tracking, #50 Signature evidence and audit trail, #51 Central contract repository, #52 Search and filtering, #53 Contract categorization, #55 Document version history, #56 Version comparison, #60 Manual obligation creation, #62 One-time obligations, #64 Due dates, #69 Renewals, #71 Terminations, #76 Contract overview dashboard, #86 Contract-specific roles & permissions, #87 Tenant isolation, #88 External access restrictions, #89 Contract audit trail, #90 Download/access logs.
- **Partial (30):** #3 Template builder, #5 Built-in document editor, #6 Document assembly, #8 Contract metadata & custom fields, #10 Missing clause detection, #13 Contract risk identification, #14 Obligation extraction, #15 Contract summarisation, #16 AI version comparison, #17 Non-standard clause ID, #18 Internal collaboration, #20 Comments & replies, #25 Review history, #32 Configurable approval rules, #33 Secure counterparty sharing, #35 External reviewer access, #42 E-signature integration, #45 Org & counterparty signers, #49 Signed document storage, #54 Contract ownership, #58 Contract activity history, #59 AI obligation extraction, #61 Obligation ownership, #63 Recurring obligations, #65 Obligation reminders, #66 Overdue tracking, #68 Amendments, #77 Contract KPIs, #91 Data retention, #92 Secure document sharing.
- **Missing (36):** #1 Predefined templates, #4 Word document import, #9 AI drafting, #11 Clause recommendations, #12 Legal language simplification, #19 Co-authoring, #21 Track changes, #22 Redlining, #24 Fill-fields permissions, #27 Parallel approvals, #31 Approval delegation, #34 Password-protected external access, #36 Counterparty comments, #37 Counterparty editing, #38 Negotiation rounds, #39 External version comparison, #40 Negotiation summaries, #41 Accept/reject proposed changes, #44 Signer ordering, #46 Witnesses, #48 Signature notifications, #57 Restore previous versions, #67 Obligation reports, #70 Extensions, #72 Automatic renewal rules, #73 Renewal reminders, #74 Amendment/renewal letter templates, #75 Contract gain/loss calculation, #78–#85 Analytics reports (milestone, performance, clause, obligation, counterparty, user performance), Calendar view, Exportable reports.
- **Needs Verification (0):** None.

---

## 4. Security & Tenant-Isolation Assessment
- **Strong:** All 12 contract tables enforce PostgreSQL `ENABLE/FORCE ROW LEVEL SECURITY` with composite `(id, tenant_id)` FKs; cross-tenant API access returns `404`; `external_vendor` is strictly scoped to `vendor_id` and `VENDOR_VISIBLE_STATUSES` and receives `403` on internal comments, approvals, AI, templates, and obligations; human-only guards block non-human AI principals from approving or sending for signature; document uploads pass through quarantine + `SignatureScanner` and download with `Cache-Control: no-store`.
- **Minor Defect Found:** In `backend/src/trust/modules/contracts/service.py` (lines 732 and 768), `emit_event` for `document.invalidated` passes `"document.invalidated"` and `p.correlation_id` in swapped argument order.

## 5. Integration & Test Coverage Gaps
- **Integration Gaps:**
  - `contracts/signature.py` has only `SandboxSignatureAdapter` (no live Zoho Sign / DocuSign / Adobe Sign adapter).
  - `trust_ai/providers.py` uses `DeterministicRuleProvider` (no live LLM provider wired).
  - `workers/runner.py` handles `vendor.onboarding.#` eligibility sync only; no scheduled worker exists for obligation reminders, recurring obligation generation, or renewal/expiry alerts.
  - `platform/integrations` and `modules/workflow` are empty placeholder packages.
- **Test Coverage Gaps:**
  - `e2e/vendor-to-contract.spec.ts` covers vendor onboarding → template → contract → approval → sandbox signature, but does **not** test creating/completing obligations, renewals, amendments, or terminations in the browser.
  - `apps/web/src/modules/contracts/pages.test.tsx` (`5` tests) does not test `ContractDetailPage` version creation, diff comparison, document upload, obligation forms, or signature actions.

## 6. Recommended Implementation Priorities (To Reach Zoho Contracts Parity)
1. **P0 — Live E-Signature & Authoring Basics:** Wire a real `SignatureProvider` adapter (signer ordering, signer email notifications, signed PDF storage), expose existing backend metadata/amendment/comment-resolve/clause-picker capabilities in `apps/web`, and fix `emit_event` arg order in `service.py:732,768`.
2. **P1 — Automated Lifecycle & Obligation Workers:** Add scheduled worker jobs for obligation reminders, recurring obligation generation, overdue escalation, and `renewal_on`/`notice_days` renewal alerts.
3. **P1 — Live LLM Provider & In-Context AI Triggers:** Connect a production LLM provider to `trust_ai` and add triggers/displays on `ContractDetailPage.tsx` for risk summary, summarisation, obligation extraction, and comparison.
4. **P2 — Rich-Text Editor, DOCX Import & Redlining:** Add DOCX import/export, rich-text clause/document editing, inline track changes, and external counterparty negotiation rounds/password-protected sharing.
5. **P3 — Analytics, Calendar & Reports:** Add contract calendar view, value/cycle-time KPIs, and exportable CSV/PDF reports.
