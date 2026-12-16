# Rooman Trust — Zoho Contracts Feature Parity Audit

**Repository:** `srujanrooman/rooman-trust-platform`  
**Product Under Audit:** Rooman Trust — Contracts Module (`backend/src/trust/modules/contracts/`, `apps/web/src/modules/contracts/`, `trust_ai`, `platform/sign`, `workers/runner.py`)  
**Reference Product:** Zoho Contracts (Free, Standard, Professional, Premium)  
**Audit Date:** 2026-12-16  
**Audit Mode:** Read-Only Evidence-Based Verification  

---

## 1. Executive Summary

Rooman Trust has built an extensive multi-tenant contract lifecycle foundation with strong PostgreSQL Row-Level Security (RLS) across all 18 contract tables, RBAC permissions, malware-scanned document uploads, sequential approvals, internal `rooman_sign` / sandbox e-signatures, recurring obligations, automated 60-second worker sweeps, and CSV/PDF report exports.

However, **strict end-to-end verification** against **144 Zoho Contracts capabilities** reveals that actual functional parity is **34.72% (50 / 144)** — significantly lower than the previously reported **89.13% (82 / 92)** in `docs/reports/rooman-trust-contracts-enterprise-completion-report.md`. The discrepancy arises because:
1. **52 newly catalogued Zoho capabilities** (across Intake Forms, Contract Hierarchy, Admin Choice Lists, Department/Team Management, CRM/Cloud/Webhook Integrations, In-Person/Offline Signing, and Enterprise Controls) were absent from the 92-feature list.
2. **Several features previously marked `IMPLEMENTED` are broken or incomplete end-to-end**, including:
   - **Approval Delegation (`ZC-E08`):** Frontend calls `POST /api/v1/contracts/{id}/actions/delegate` (`ContractDetailPage.tsx:271`), whereas the backend route is `POST /api/v1/contracts/{id}/approvals/{stage_no}/delegate` (`router.py:597`), causing runtime failure.
   - **Negotiation Rounds (`ZC-D07`):** Frontend hides the entire Negotiation Rounds section—including the `New Round` button—whenever `items.length === 0` (`ContractDetailPage.tsx:725`), making it impossible to create the first round in the UI.
   - **Rich-Text Editor (`ZC-C12`):** `ContractDetailEnterpriseSection.tsx:207` passes `initialText=""` instead of `currentVer.body_text`, opening a blank editor, and `RichContractEditor.tsx:66` uses deprecated `document.execCommand()`.
   - **Parallel Approvals (`ZC-E04`), Template Preview (`ZC-C04`), Auto-Renewal Rules (`ZC-A15`):** Implemented in backend only; no frontend UI exists.
   - **AI Job Execution (`ZC-L02`–`L05`, `L07`, `L09`):** `AIGateway.execute_job()` is never invoked by `workers/runner.py` (no `ai.job.requested` consumer), and `ApprovedCloudProvider` raises `ProviderUnavailableError` unless a custom `httpx.AsyncBaseTransport` is injected.

### Overall Parity Scorecard

| Classification | Count | Share of Total |
|---|---:|---:|
| **FULLY IMPLEMENTED** | **50** | 34.72% |
| **PARTIALLY IMPLEMENTED** | **70** | 48.61% |
| **UI ONLY** | **0** | 0.00% |
| **BACKEND ONLY** | **3** | 2.08% |
| **MISSING** | **21** | 14.58% |
| **BLOCKED** | **0** | 0.00% |
| **NOT APPLICABLE** | **0** | 0.00% |
| **Total Verified Reference Features** | **144** | **100.00%** |

$$\text{Strict Functional Parity} = \frac{50}{144 - 0} \times 100 = 34.72\%$$

*(Separate code-presence coverage including `PARTIALLY IMPLEMENTED` and `BACKEND ONLY` is `123 / 144 = 85.42%`, which must not be conflated with strict end-to-end parity.)*

---

## 2. Reference Research & Verification Methodology

1. **Reference Catalogue:** Built from official Zoho Contracts product pages, edition matrices, Knowledge Base user guides, release notes, and REST API v1 docs (see [zoho-contracts-feature-catalogue.md](file:///c:/Users/Srujan%20Gowda%20N/Downloads/Rooman_Trust_Master_Package_v1.4/rooman-trust-platform/docs/audits/zoho-contracts-feature-catalogue.md)).
2. **Codebase Inspection:** Inspected `backend/src/trust/modules/contracts/*`, `backend/migrations/versions/20261205_0004_contracts.py`, `20261210_0009_contracts_enterprise.py`, `20261228_0028_contract_negotiation_round.py`, `apps/web/src/modules/contracts/*`, `apps/web/src/app/App.tsx`, `apps/web/src/modules/settings/SettingsPage.tsx`, `backend/src/trust/modules/trust_ai/*`, `backend/src/trust/platform/sign/*`, `backend/src/trust/platform/integrations/*`, `backend/src/trust/workers/runner.py`.
3. **Test Execution Observed in Audit Session:**
   - Backend unit tests (`pytest tests/unit/test_contract_rules.py tests/unit/test_contracts_documents.py tests/unit/test_contracts_ai.py -q`): **20 passed** (11.16s).
   - Frontend unit tests (`npx vitest run src/modules/contracts/pages.test.tsx`): **6 passed** (9.44s).
   - Backend integration tests (`pytest tests/integration/test_contracts*.py -q`): **13 skipped** in this sandbox because Docker/PostgreSQL is unavailable.

---

## 3. Category-Wise Parity Breakdown

| Category | Total | Fully | Partial | UI Only | Backend Only | Missing | Strict Parity |
|---|---:|---:|---:|---:|---:|---:|---:|
| A. Contract Lifecycle Management | 16 | 5 | 8 | 0 | 1 | 2 | 31.25% (5/16) |
| B. Repository & Document Management | 14 | 7 | 6 | 0 | 0 | 1 | 50.00% (7/14) |
| C. Templates & Authoring | 13 | 4 | 7 | 0 | 1 | 1 | 30.77% (4/13) |
| D. Review & Negotiation | 14 | 2 | 11 | 0 | 0 | 1 | 14.29% (2/14) |
| E. Workflow & Approvals | 11 | 5 | 4 | 0 | 1 | 1 | 45.45% (5/11) |
| F. Electronic Signatures & Execution | 11 | 3 | 6 | 0 | 0 | 2 | 27.27% (3/11) |
| G. Obligations & Compliance | 9 | 4 | 4 | 0 | 0 | 1 | 44.44% (4/9) |
| H. Notifications & Reminders | 8 | 3 | 3 | 0 | 0 | 2 | 37.50% (3/8) |
| I. Search, Analytics & Reporting | 12 | 4 | 6 | 0 | 0 | 2 | 33.33% (4/12) |
| J. Users, Roles & Administration | 10 | 5 | 3 | 0 | 0 | 2 | 50.00% (5/10) |
| K. Integrations & Automation | 7 | 1 | 2 | 0 | 0 | 4 | 14.29% (1/7) |
| L. AI Capabilities | 10 | 0 | 9 | 0 | 0 | 1 | 0.00% (0/10) |
| M. Security & Enterprise Controls | 9 | 7 | 1 | 0 | 0 | 1 | 77.78% (7/9) |
| **Total** | **144** | **50** | **70** | **0** | **3** | **21** | **34.72% (50/144)** |

---

## 4. Master Feature Parity Matrix (144 Capabilities)

### A. Contract Lifecycle Management (16 Features)
| ID | Zoho feature | Reference source | Rooman implementation | Backend evidence | Frontend evidence | Tests | Status | Gap |
|---|---|---|---|---|---|---|---|---|
| ZC-A01 | Contract creation | Zoho KB — Creating Contracts | Create contract from form/template | `POST /api/v1/contracts` (`router.py:309`), `service.py:create_contract`, `Contract` (`0004`) | `pages.tsx:109` | `test_contracts.py`, `pages.test.tsx`, `vendor-to-contract.spec.ts` | **FULLY IMPLEMENTED** | None |
| ZC-A02 | Contract drafting | Zoho Features — Authoring | Plain text + rich-text editor | `POST /versions`, `PUT /autosave` (`router.py:466,769`), `ContractVersion` | `ContractDetailPage.tsx`, `RichContractEditor.tsx` | `test_contracts.py`, `pages.test.tsx` | **PARTIALLY IMPLEMENTED** | `ContractDetailEnterpriseSection.tsx:207` passes `initialText=""` instead of `currentVer.body_text`; uses deprecated `document.execCommand()` |
| ZC-A03 | Contract types | Zoho KB — Contract Types | Fixed 7-type enum | `catalogue.py` (`CONTRACT_TYPES`), `Contract.contract_type` | `pages.tsx` | `test_contracts.py` | **PARTIALLY IMPLEMENTED** | Hardcoded list; no custom contract type builder or per-type workflow defaults |
| ZC-A04 | Contract hierarchy (MSA/SOW) | Zoho What's New — Hierarchy | `parent_contract_id` + `relationship_kind` | `Contract.parent_contract_id` (`models.py:101`), `service.py` | `ContractDetailPage.tsx` (badge only) | `test_contracts.py` | **PARTIALLY IMPLEMENTED** | No UI to link/create SOWs under MSA or view hierarchy tree |
| ZC-A05 | Contract intake forms | Zoho KB — Intake Forms | Not implemented in Contracts | None (`forms` module is independent) | None | None | **MISSING** | No intake form builder or intake-to-contract auto-creation |
| ZC-A06 | Contract metadata | Zoho KB — Contract Fields | Core fields in DB/API | `Contract` (`0004`), `PUT /contracts/{id}` (`router.py:454`) | `pages.tsx`, `ContractDetailEnterpriseSection.tsx:495` | `test_contracts.py` | **PARTIALLY IMPLEMENTED** | `metaForm` starts empty; Create UI omits `start_on`, `end_on`, `renewal_on`, `notice_days`, currency (hardcoded `INR`) |
| ZC-A07 | Contract categorization | Zoho KB — Choice Lists | Contract type categorization | `catalogue.py` (`CONTRACT_TYPES`), `Contract.contract_type` | `pages.tsx` | `test_contracts.py` | **FULLY IMPLEMENTED** | None |
| ZC-A08 | Contract numbering / file naming | Zoho KB — Contract Settings | UUID primary keys only | `Contract.id` (`models.py`) | None | None | **MISSING** | No configurable auto-numbering (e.g. `CNT-2026-001`) or file-naming templates |
| ZC-A09 | Contract ownership & transfer | Zoho KB — Deactivating Users | Creator stored as `owner_id` | `Contract.owner_id` (`models.py`) | Not displayed/editable in UI | `test_contracts.py` | **PARTIALLY IMPLEMENTED** | No ownership reassignment endpoint or bulk transfer on user deactivation |
| ZC-A10 | Contract assignment | Zoho KB — Collaboration | Collaborator assignment | `GET/POST /collaborators` (`router.py:830-850`), `ContractCollaborator` (`0009`) | `ContractDetailPage.tsx:832-888` | `test_contracts_enterprise.py` | **PARTIALLY IMPLEMENTED** | UI displays raw `user_id` UUIDs, requires manual UUID input, no remove/revoke action |
| ZC-A11 | Contract status management | Zoho KB — Lifecycle | 14-state lifecycle machine | `catalogue.py` (`TRANSITIONS`), `POST /actions/{action}` (`router.py:679`) | `ContractDetailPage.tsx:150` | `test_contracts.py`, `vendor-to-contract.spec.ts` | **FULLY IMPLEMENTED** | None |
| ZC-A12 | Amendments | Zoho KB — Amendments | Backend `relationship_kind="amendment"` | `service.py:create_contract`, `Contract.parent_contract_id` | `ContractDetailPage.tsx` (badge only) | `test_contracts.py` | **PARTIALLY IMPLEMENTED** | No UI to create an amendment from an executed contract |
| ZC-A13 | Renewals | Zoho KB — Renewals | Start & complete renewal actions | `POST /actions/renew`, `POST /actions/complete-renewal` (`router.py:679`) | `ContractDetailPage.tsx` | `test_contracts.py` | **FULLY IMPLEMENTED** | None |
| ZC-A14 | Extensions | Zoho KB — Extensions | Term extension endpoint & UI | `POST /contracts/{id}/extend` (`router.py:980`), `enterprise.py` | `ContractDetailEnterpriseSection.tsx:166` | `test_contracts_enterprise.py` | **FULLY IMPLEMENTED** | None (note: `extend` accepts raw `dict` in router) |
| ZC-A15 | Automatic renewal rules | Zoho KB — Renewals | Backend fields + 60s worker sweep | `Contract.auto_renew`, `auto_renew_term_days` (`0009`), `enterprise.py:1351`, `runner.py:575` | None | `test_contracts_enterprise.py` | **BACKEND ONLY** | No frontend UI to enable `auto_renew` or configure `auto_renew_term_days` |
| ZC-A16 | Termination, expiration, archival & closure | Zoho KB — Terminations & Delete | Terminate, expire, archive | `POST /actions/terminate`, `archive`, `enterprise.py:1351` | `ContractDetailPage.tsx` | `test_contracts.py` | **PARTIALLY IMPLEMENTED** | No draft contract delete endpoint/UI (closure) |

### B. Contract Repository and Document Management (14 Features)
| ID | Zoho feature | Reference source | Rooman implementation | Backend evidence | Frontend evidence | Tests | Status | Gap |
|---|---|---|---|---|---|---|---|---|
| ZC-B01 | Centralized contract repository | Zoho Features — Repository | Multi-tenant contract list | `GET /api/v1/contracts` (`router.py:284`), `Contract` (`0004`) | `pages.tsx` | `test_contracts.py`, `pages.test.tsx` | **FULLY IMPLEMENTED** | None |
| ZC-B02 | Document upload / Word import | Zoho KB — Importing Contracts | PDF/TXT upload + OOXML DOCX import | `POST /versions/{v}/documents`, `POST /import-docx` (`router.py:494,797`), `documents.py` | `ContractDetailPage.tsx`, `ContractDetailEnterpriseSection.tsx:192` | `test_contracts.py`, `test_contracts_documents.py` | **FULLY IMPLEMENTED** | None |
| ZC-B03 | Document download / export | Zoho KB — Revisions & Export | Download file + export PDF/DOCX | `GET /documents/download`, `GET /export?fmt=pdf\|docx` (`router.py:510,808`) | `ContractDetailPage.tsx:489`, `ContractDetailEnterpriseSection.tsx:217` | `test_contracts.py`, `test_contracts_documents.py` | **FULLY IMPLEMENTED** | None |
| ZC-B04 | Document preview | Zoho KB — Repository | Plain text `<pre>` display | `ContractVersion.body_text` | `ContractDetailPage.tsx` | `test_contracts.py` | **PARTIALLY IMPLEMENTED** | No inline PDF/DOCX visual previewer |
| ZC-B05 | Document versioning | Zoho KB — Revisions | Immutable `ContractVersion` | `POST /versions` (`router.py:466`), `ContractVersion` (`0004`) | `ContractDetailPage.tsx:160` | `test_contracts.py` | **FULLY IMPLEMENTED** | None |
| ZC-B06 | Version comparison | Zoho KB — Revisions | Unified text diff | `GET /versions/compare` (`router.py:483`), `service.py:compare_versions` | `ContractDetailPage.tsx:512-535` | `test_contracts.py` | **PARTIALLY IMPLEMENTED** | UI hardcodes `versions[1] -> versions[0]` instead of allowing arbitrary version selection |
| ZC-B07 | Restore previous version | Zoho KB — Revisions | Restore version as new draft | `POST /versions/{v}/restore` (`router.py:787`), `enterprise.py` | `ContractDetailEnterpriseSection.tsx:177` | `test_contracts_enterprise.py` | **FULLY IMPLEMENTED** | None |
| ZC-B08 | Document replacement | Zoho KB — Managing Contracts | Re-upload on draft version | `POST /versions/{v}/documents` (`router.py:494`) | `ContractDetailPage.tsx:176` | `test_contracts.py` | **PARTIALLY IMPLEMENTED** | No explicit replace/remove document action in UI |
| ZC-B09 | Document classification | Zoho KB — Repository | Type classification | `Contract.contract_type`, `catalogue.py` | `pages.tsx` | `test_contracts.py` | **FULLY IMPLEMENTED** | None |
| ZC-B10 | Document search | Zoho Features — Repository | SQL `ILIKE` on title/summary | `service.py:list_contracts` (`q`) | `pages.tsx:65` | `test_contracts.py` | **PARTIALLY IMPLEMENTED** | Does not search inside uploaded PDF/DOCX content or clauses |
| ZC-B11 | Metadata-based filtering | Zoho KB — Repository Views | Query params on `GET /contracts` | `router.py:284-294` (`status`, `vendor_id`, `contract_type`, `expiring_within_days`) | `pages.tsx:60-65` (`q` & `status` only) | `test_contracts.py` | **PARTIALLY IMPLEMENTED** | UI omits `vendor_id`, `contract_type`, `expiring_within_days`, `vendor_status_flag` filters |
| ZC-B12 | Folder or category organization | Zoho KB — Repository | None | None | None | None | **MISSING** | No folders or custom category tree |
| ZC-B13 | Document access permissions | Zoho KB — Sharing & Permissions | RBAC + vendor scoping + AV gate | `doc_access.py`, `service.py:download_version_document`, `_common.py:scope_contract` | `ContractDetailPage.tsx` | `test_contracts.py` | **FULLY IMPLEMENTED** | None |
| ZC-B14 | Attachments & related documents | Zoho KB — Attachments | Single file per version | `ContractVersion.document_storage_key` | `ContractDetailPage.tsx` | `test_contracts.py` | **PARTIALLY IMPLEMENTED** | No multi-file supporting attachments (insurance certs, specs, licenses) per contract |

### C. Contract Templates and Authoring (13 Features)
| ID | Zoho feature | Reference source | Rooman implementation | Backend evidence | Frontend evidence | Tests | Status | Gap |
|---|---|---|---|---|---|---|---|---|
| ZC-C01 | Predefined templates | Zoho Pricing — Paid Editions | 4 predefined templates seeded via API/UI | `documents.py:23-127`, `POST /contract-templates/seed-predefined` (`router.py:180`) | `ContractTemplatesPage.tsx:73` | `test_contracts_documents.py` | **FULLY IMPLEMENTED** | 4 templates vs Zoho's 14 (non-blocking content gap) |
| ZC-C02 | Custom templates | Zoho KB — Templates | Create, approve, retire templates | `templates.py`, `router.py:157-206`, `ContractTemplate` (`0004`) | `ContractTemplatesPage.tsx` | `test_contracts.py`, `pages.test.tsx`, `vendor-to-contract.spec.ts` | **FULLY IMPLEMENTED** | None |
| ZC-C03 | Template builder | Zoho KB — Template Builder | Plain `{{key}}` textarea + JSON schema | `_common.py:render_template`, `ContractTemplate.variables_schema` (`0009`) | `ContractTemplatesPage.tsx` | `test_contract_rules.py` | **PARTIALLY IMPLEMENTED** | No visual drag-and-drop/conditional section builder or field mapping UI |
| ZC-C04 | Template preview | Zoho KB — Templates | Backend preview endpoint only | `POST /contract-templates/{id}/preview` (`router.py:187`), `enterprise.py:167` | None | None | **BACKEND ONLY** | No UI in `ContractTemplatesPage.tsx`; `render_preview` also lacks `is_external` block |
| ZC-C05 | Template version management | Zoho KB — Templates | Draft/approved/retired statuses | `ContractTemplate.status`, `templates.py:transition_template` | `ContractTemplatesPage.tsx` | `test_contracts.py` | **PARTIALLY IMPLEMENTED** | No template version numbering or revision history |
| ZC-C06 | Template permissions | Zoho KB — Admin & Roles | `contract.edit` / `contract.approve`, blocks external | `templates.py`, `router.py:157-206` | `ContractTemplatesPage.tsx` | `test_contracts.py`, `pages.test.tsx` | **FULLY IMPLEMENTED** | None |
| ZC-C07 | Clause library | Zoho Features — Clause Library | Create, approve, retire clauses | `templates.py`, `router.py:209-240`, `ClauseLibraryItem` (`0004`) | `ContractTemplatesPage.tsx` | `test_contracts.py`, `pages.test.tsx` | **FULLY IMPLEMENTED** | None |
| ZC-C08 | Clause categorization | Zoho KB — Clause Library | Flat `category` string | `ClauseLibraryItem.category` | `ContractTemplatesPage.tsx` | `test_contracts.py` | **PARTIALLY IMPLEMENTED** | No searchable clause picker/category filter during contract authoring |
| ZC-C09 | Dynamic / system fields | Zoho KB — System Fields | 7 fixed `{{key}}` keys | `_common.py:render_template` | `ContractTemplatesPage.tsx` | `test_contract_rules.py` | **PARTIALLY IMPLEMENTED** | Limited to 7 hardcoded keys; no party address/date/amount auto-binding |
| ZC-C10 | Custom fields | Zoho KB — Custom Fields | `Contract.custom_fields` JSONB | `PUT /contracts/{id}/custom-fields` (`router.py:853`), `enterprise.py:442` | `ContractDetailEnterpriseSection.tsx:514` | `test_contracts_enterprise.py` | **PARTIALLY IMPLEMENTED** | UI does not display existing `custom_fields` and only submits 1 key/value at a time |
| ZC-C11 | Merge fields / document assembly | Zoho KB — Document Assembly | Backend `clause_library_item_ids` + `POST /clauses` | `service.py:create_contract`, `router.py:533` | `pages.tsx` (template select only) | `test_contracts.py` | **PARTIALLY IMPLEMENTED** | Create UI lacks clause picker; Detail page never renders `c.clauses` or calls `POST /clauses` |
| ZC-C12 | Built-in rich-text editor | Zoho Features — Authoring | `RichContractEditor.tsx` + `rich_html` | `ContractVersion.rich_html` (`0009`), `documents.py:sanitize_rich_html` | `RichContractEditor.tsx`, `ContractDetailEnterpriseSection.tsx:207` | `pages.test.tsx` | **PARTIALLY IMPLEMENTED** | Passes `initialText=""` (opens blank), uses deprecated `document.execCommand()`, regex sanitizer |
| ZC-C13 | MS Word integration | Zoho What's New — MS Word | None | None (DOCX import/export only) | None | None | **MISSING** | No Microsoft Word add-in or desktop sync |

### D. Contract Review and Negotiation (14 Features)
| ID | Zoho feature | Reference source | Rooman implementation | Backend evidence | Frontend evidence | Tests | Status | Gap |
|---|---|---|---|---|---|---|---|---|
| ZC-D01 | Internal review & collaboration | Zoho KB — Collaboration | Comments + WS collab room | `router.py:551,1117`, `service.py`, `enterprise.py` | `ContractDetailPage.tsx`, `RichContractEditor.tsx` | `test_contracts.py`, `test_contracts_enterprise.py` | **PARTIALLY IMPLEMENTED** | WS `_COLLAB_ROOMS` is process-local memory; `draft_sync` lacks `contract.edit` check & HTML sanitization |
| ZC-D02 | Co-authoring | Zoho Features — Collaboration | WS `draft_sync` broadcast | `router.py:1117-1174` | `RichContractEditor.tsx:31` | `test_contracts_enterprise.py` | **PARTIALLY IMPLEMENTED** | No CRDT/OT; process-local; unauthenticated `draft_sync` permission check |
| ZC-D03 | External review / counterparty sharing | Zoho KB — Negotiation | `ContractShareLink` + `ExternalSharePage` | `router.py:910-977`, `enterprise.py:678-865` | `ExternalSharePage.tsx` | `test_contracts_enterprise.py` | **PARTIALLY IMPLEMENTED** | **Security defect:** `access_shared_contract` returns internal `ContractComment` rows (`is_external=False`) to external link holders |
| ZC-D04 | Password-protected external access | Zoho KB — Negotiation | SHA-256 token + Argon2 password + expiry | `ContractShareLink` (`0009`), `enterprise.py:678-775` | `ExternalSharePage.tsx` | `test_contracts_enterprise.py` | **FULLY IMPLEMENTED** | None |
| ZC-D05 | Review assignments / collaborator roles | Zoho KB — Collaboration | `ContractCollaborator` (`owner\|editor\|reviewer\|fill_fields\|viewer`) | `router.py:830-850`, `enterprise.py` | `ContractDetailPage.tsx:832-888` | `test_contracts_enterprise.py` | **PARTIALLY IMPLEMENTED** | UI displays raw UUIDs, requires typing UUIDs, no remove/revoke collaborator |
| ZC-D06 | Fill-fields permissions | Zoho KB — Collaboration | Backend role check on `custom-fields` | `router.py:853-862`, `enterprise.py:442` | None | None | **PARTIALLY IMPLEMENTED** | No field-only restricted UI mode for `fill_fields` collaborators |
| ZC-D07 | Negotiation rounds | Zoho KB — Negotiation | `ContractNegotiationRound` (`0028`) | `router.py:1072-1111`, `enterprise.py:1716-1826` | `ContractDetailPage.tsx:725-782` | None observed | **PARTIALLY IMPLEMENTED** | UI hides entire section when `items.length === 0` (cannot create round 1); redlines/comments not FK-linked to rounds |
| ZC-D08 | Redlining | Zoho Features — Redlining | `ContractRedline` create/decide | `router.py:865-900`, `enterprise.py:500-561` | `ContractDetailEnterpriseSection.tsx:322`, `ExternalSharePage.tsx` | `test_contracts_enterprise.py` | **PARTIALLY IMPLEMENTED** | Manual text-input forms (`section_label`/`original_text`/`proposed_text`), not inline document redlining; missing `EDITABLE_STATUSES` guard |
| ZC-D09 | Track changes | Zoho Features — Redlining | None | None | None | None | **MISSING** | No inline edit-time track changes in `RichContractEditor.tsx` |
| ZC-D10 | Comments & annotations | Zoho KB — Collaboration | Flat `ContractComment` list | `router.py:551-567`, `ContractComment` (`0004`) | `ContractDetailPage.tsx:809` | `test_contracts.py` | **PARTIALLY IMPLEMENTED** | No inline text-range annotations |
| ZC-D11 | Discussion threads & resolution | Zoho KB — Collaboration | Backend `parent_comment_id` + `/resolve` | `router.py:570`, `ContractComment.parent_comment_id` (`0009`) | None in `ContractDetailPage.tsx` | `test_contracts.py` | **PARTIALLY IMPLEMENTED** | No "Resolve" button and no threaded reply UI in `ContractDetailPage.tsx` |
| ZC-D12 | Review & negotiation history | Zoho KB — Contract Activities | Scoped `AuditEvent` timeline | `GET /contracts/{id}/activity` (`router.py:903`), `enterprise.py` | `ContractDetailEnterpriseSection.tsx:109` | `test_contracts.py` | **FULLY IMPLEMENTED** | None |
| ZC-D13 | Negotiation summaries | Zoho KB — Negotiation | `ContractNegotiationRound.summary` | `enterprise.py:1780-1826` | `ContractDetailPage.tsx:782` (`window.prompt`) | None | **PARTIALLY IMPLEMENTED** | Unreachable in UI when 0 rounds exist; uses `window.prompt()` |
| ZC-D14 | Offline negotiation | Zoho What's New — Offline Negotiation | Draft file upload | `POST /versions/{v}/documents` | `ContractDetailPage.tsx` | `test_contracts.py` | **PARTIALLY IMPLEMENTED** | No dedicated offline negotiation status or counterparty-upload-back workflow |

### E. Workflow and Approvals (11 Features)
| ID | Zoho feature | Reference source | Rooman implementation | Backend evidence | Frontend evidence | Tests | Status | Gap |
|---|---|---|---|---|---|---|---|---|
| ZC-E01 | Configurable workflows | Zoho What's New — Approvals | Tenant `four_eyes` & `threshold` | `tenancy/router.py:93`, `service.py:default_stages_for_value` | `SettingsPage.tsx` | `test_contract_rules.py` | **PARTIALLY IMPLEMENTED** | No UI to build custom multi-stage workflow templates per contract type |
| ZC-E02 | Conditional approvals | Zoho What's New — Conditional Approvals | Value threshold check only | `catalogue.py:default_stages_for_value` | `SettingsPage.tsx` | `test_contract_rules.py` | **PARTIALLY IMPLEMENTED** | No criteria builder (type/department/risk) or fallback rules |
| ZC-E03 | Sequential approvals | Zoho KB — Approvals | Sequential `ContractApproval` stages | `service.py:submit-approval`, `approve_stage` | `ContractDetailPage.tsx` | `test_contracts.py`, `vendor-to-contract.spec.ts` | **FULLY IMPLEMENTED** | None |
| ZC-E04 | Parallel approvals | Zoho Pricing — Approvals | Backend `approval_mode="parallel"` | `ContractApproval.approval_mode` (`0009`), `service.py` | None in `ContractDetailPage.tsx:365-373` | `test_contracts_enterprise.py` | **BACKEND ONLY** | No UI toggle for `approval_mode="parallel"` or custom `stages` |
| ZC-E05 | Multi-level & multiple approvers | Zoho KB — Approvals | Multi-stage + `DISTINCT_APPROVER_REQUIRED` | `service.py:approve_stage`, `ContractApproval` | `ContractDetailPage.tsx` | `test_contracts.py` | **FULLY IMPLEMENTED** | None |
| ZC-E06 | Role-based approval | Zoho KB — Approvals | `required_role` enforced per stage | `ContractApproval.required_role`, `service.py` | `ContractDetailPage.tsx` | `test_contracts.py` | **FULLY IMPLEMENTED** | None |
| ZC-E07 | Approve/reject & comments | Zoho KB — Approvals | Mandatory comment on reject | `POST /approve` (`router.py:580`), `service.py:approve_stage` | `ContractDetailPage.tsx:196` | `test_contracts.py`, `pages.test.tsx`, `vendor-to-contract.spec.ts` | **FULLY IMPLEMENTED** | None |
| ZC-E08 | Approval delegation | Zoho KB — Approvals | Backend route + broken UI URL | `POST /approvals/{stage_no}/delegate` (`router.py:597`), `enterprise.py:868` | `ContractDetailPage.tsx:271` (calls `/actions/delegate`!) | `test_contracts_enterprise.py` | **PARTIALLY IMPLEMENTED** | **Broken UI-backend route mismatch** (`/actions/delegate` -> 404/405); backend also lacks `required_role` check on delegator |
| ZC-E09 | Reassignment & resubmission | Zoho KB — Approvals | Resubmission after `request-changes` | `service.py:transition` | `ContractDetailPage.tsx` | `test_contracts.py` | **PARTIALLY IMPLEMENTED** | Resubmission works; no admin approval reassignment workflow |
| ZC-E10 | Approval reminders & escalations | Zoho KB — Approvals | Column `reminder_sent_at` only | `ContractApproval.reminder_sent_at` (`0009`) | None | None | **MISSING** | No worker or endpoint sends approval reminders or SLA escalations |
| ZC-E11 | Workflow history | Zoho KB — Contract Activities | Approval stages + audit log | `ContractApproval`, `AuditEvent` | `ContractDetailPage.tsx` | `test_contracts.py` | **FULLY IMPLEMENTED** | None |

### F. Electronic Signatures and Execution (11 Features)
| ID | Zoho feature | Reference source | Rooman implementation | Backend evidence | Frontend evidence | Tests | Status | Gap |
|---|---|---|---|---|---|---|---|---|
| ZC-F01 | Native electronic signature | Zoho Pricing — E-Signatures | `platform/sign` (`rooman_sign`) + `SandboxSignatureAdapter` | `platform/sign/router.py`, `execution.py:106`, `events.py:handle_sign_event` | `SignPortalPage.tsx`, `ContractDetailPage.tsx` | `test_rooman_sign.py`, `test_contracts.py` | **PARTIALLY IMPLEMENTED** | Default `signature_provider` is `"sandbox"`; `SignPortalPage` ignores `session.fields`; no `/sign/envelopes` management UI |
| ZC-F02 | Third-party e-sign integration | Zoho What's New — DocuSign | `WebhookHttpSignatureAdapter` (unwired) | `signature.py` (`WebhookHttpSignatureAdapter`), `execution.py:46` (hardcodes `SandboxSignatureAdapter`) | None | `test_contract_rules.py` | **PARTIALLY IMPLEMENTED** | No Zoho Sign, DocuSign, or Adobe Sign adapter; `WebhookHttpSignatureAdapter` is never instantiated in `execution.py` |
| ZC-F03 | Signature requests & signer assignment | Zoho KB — Signatures | Send for signature + webhook/outbox | `POST /send-for-signature` (`router.py:615`), `execution.py` | `ContractDetailPage.tsx:209` | `test_contracts.py`, `vendor-to-contract.spec.ts` | **FULLY IMPLEMENTED** | None |
| ZC-F04 | Signing order | Zoho KB — Signatures | Backend `signing_order="sequential"` | `SignatureRequest.signing_order` (`0009`), `execution.py` | None in `ContractDetailPage.tsx:606-635` | `test_contracts_documents.py` | **PARTIALLY IMPLEMENTED** | Frontend form has no `signing_order` selector |
| ZC-F05 | Multiple signers (org & counterparty) | Zoho KB — Signatures | Backend `signers[]` JSONB | `SignatureRequest.signers` (`0004`), `execution.py` | `ContractDetailPage.tsx:606-635` (1 signer input) | `test_contracts.py` | **PARTIALLY IMPLEMENTED** | UI only accepts 1 signer; no structural org vs counterparty signer validation |
| ZC-F06 | Witnesses | Zoho KB — Signatures | `POST /witness-attest` | `router.py:1052`, `enterprise.py` | `ContractDetailEnterpriseSection.tsx:575` | `test_contracts_enterprise.py` | **PARTIALLY IMPLEMENTED** | Manual attestation endpoint only (raw `dict`); no witness signing invitation flow |
| ZC-F07 | In-person signing | Zoho Pricing — Premium | None | None | None | None | **MISSING** | No in-person/kiosk signing workflow |
| ZC-F08 | Offline signature toggle | Zoho What's New — Offline Signature | None | None | None | None | **MISSING** | No offline signature toggle / wet-ink executed upload flow |
| ZC-F09 | Signature status & reminders | Zoho KB — Signature Settings | Status tracking | `SignatureRequest.status`, `execution.py` | `ContractDetailPage.tsx` | `test_contracts.py`, `vendor-to-contract.spec.ts` | **PARTIALLY IMPLEMENTED** | Status tracking works; no configurable recurring signing reminders |
| ZC-F10 | Completed signed document storage | Zoho KB — Signatures | Signed PDF stored & downloadable | `SignatureRequest.signed_document_key` (`0009`), `GET /signed-document` (`router.py:632`) | `ContractDetailEnterpriseSection.tsx:242` | `test_contracts_documents.py` | **FULLY IMPLEMENTED** | None |
| ZC-F11 | Execution history & audit trail | Zoho KB — Signatures | Evidence `.txt` + `AuditEvent` | `GET /signature-evidence` (`router.py:664`), `execution.py` | `ContractDetailPage.tsx:655` | `test_contracts.py`, `vendor-to-contract.spec.ts` | **FULLY IMPLEMENTED** | None |

### G. Contract Obligations and Compliance (9 Features)
| ID | Zoho feature | Reference source | Rooman implementation | Backend evidence | Frontend evidence | Tests | Status | Gap |
|---|---|---|---|---|---|---|---|---|
| ZC-G01 | Obligation tracking | Zoho KB — Obligations | Obligation CRUD | `GET/POST/PUT /obligations` (`router.py:702-743`), `ContractObligation` | `ContractDetailPage.tsx` | `test_contracts.py` | **FULLY IMPLEMENTED** | None |
| ZC-G02 | Task vs non-task obligations | Zoho KB — Obligations | None | `ContractObligation` (single type) | None | None | **MISSING** | No task vs non-task obligation classification |
| ZC-G03 | Milestone & key dates tracking | Zoho KB — Obligations | `due_on` + calendar + dashboard | `ContractObligation.due_on`, `GET /calendar` | `ContractDetailPage.tsx`, `ContractsCalendarPanel` | `test_contracts.py` | **FULLY IMPLEMENTED** | None |
| ZC-G04 | Payment & renewal obligations | Zoho KB — Obligations | Generic `title`/`description` only | `ContractObligation` | `ContractDetailPage.tsx` | `test_contracts.py` | **PARTIALLY IMPLEMENTED** | No structured payment amount, currency, or obligation category |
| ZC-G05 | Recurring obligations | Zoho KB — Obligations | `once\|monthly\|quarterly\|annual` auto-gen | `execution.py`, `ContractObligation.next_occurrence_id` (`0009`) | `ContractDetailPage.tsx` | `test_contracts.py` | **FULLY IMPLEMENTED** | None |
| ZC-G06 | Responsibility assignment | Zoho KB — Obligations | Backend `owner_id` | `ContractObligation.owner_id` (`0004`) | Not shown/editable in `ContractDetailPage.tsx` | `test_contracts.py` | **PARTIALLY IMPLEMENTED** | No UI owner selector or display |
| ZC-G07 | Completion tracking & evidence | Zoho KB — Obligations | Text `evidence_note` + backend file upload | `POST /obligations/{id}/evidence` (`router.py:1020`) | `ContractDetailPage.tsx:902-908` (text note only) | `test_contracts.py` | **PARTIALLY IMPLEMENTED** | No file upload UI for `POST /obligations/{id}/evidence` |
| ZC-G08 | Exception handling & overdue tracking | Zoho KB — Obligations | Computed `overdue` + 7-day sweep | `execution.py`, `enterprise.py:1351` | `ContractDetailPage.tsx` | `test_contracts.py` | **PARTIALLY IMPLEMENTED** | No exception/waiver status or escalation workflow |
| ZC-G09 | Obligation reminder schedules | Zoho KB — Obligations | Manual remind + 60s worker sweep | `POST /obligations/{id}/remind`, `runner.py:575` | `ContractDetailPage.tsx:256` | `test_contracts.py` | **FULLY IMPLEMENTED** | None |

### H. Notifications and Reminders (8 Features)
| ID | Zoho feature | Reference source | Rooman implementation | Backend evidence | Frontend evidence | Tests | Status | Gap |
|---|---|---|---|---|---|---|---|---|
| ZC-H01 | Email notifications | Zoho KB — Notifications | `SmtpMailer` on obligation reminders | `execution.py`, `enterprise.py:1351` | None | `test_contracts.py` | **PARTIALLY IMPLEMENTED** | Not dispatched for approval/signature events in default mode; requires prod SMTP |
| ZC-H02 | In-app notifications | Zoho KB — Notifications | `ContractNotification` center | `GET /notifications`, `POST /notifications/{id}/read` (`router.py:383-394`) | `ContractsNotificationsPanel` (`ContractsEnterprisePanels.tsx:220`) | `test_contracts_enterprise.py` | **FULLY IMPLEMENTED** | None (note: separate from `modules/notifications`) |
| ZC-H03 | Expiration & renewal reminders | Zoho KB — Renewals | 60s periodic worker sweep | `enterprise.py:1351`, `runner.py:575` | `ContractsNotificationsPanel` | `test_contracts_enterprise.py` | **FULLY IMPLEMENTED** | None |
| ZC-H04 | Obligation reminders | Zoho KB — Obligations | Manual + 60s periodic worker sweep | `router.py:746`, `enterprise.py:1351`, `runner.py:575` | `ContractDetailPage.tsx`, `ContractsNotificationsPanel` | `test_contracts.py` | **FULLY IMPLEMENTED** | None |
| ZC-H05 | Approval & assignment notifications | Zoho KB — Approvals | None | None | None | None | **MISSING** | No notification emitted when approval stage is assigned or decided |
| ZC-H06 | Signature notifications | Zoho KB — Signatures | Outbox event only (default sandbox) | `execution.py:154`, `platform/sign/service.py` | None | `test_rooman_sign.py` | **PARTIALLY IMPLEMENTED** | No signer email dispatched under default `SandboxSignatureAdapter` |
| ZC-H07 | Escalation notifications | Zoho KB — Approvals & Obligations | None | None | None | None | **MISSING** | No SLA breach / manager escalation notifications |
| ZC-H08 | Notification preferences & history | Zoho KB — Settings | `ContractNotificationPreference` | `GET/PUT /notification-preferences` (`router.py:397-416`) | `ContractsEnterprisePanels.tsx:230-268` | `test_contracts_enterprise.py` | **PARTIALLY IMPLEMENTED** | UI only toggles `email_enabled`; omits `in_app_enabled`, `renewal_days_before`, `obligation_days_before`, `approval_reminders` |

### I. Search, Analytics and Reporting (12 Features)
| ID | Zoho feature | Reference source | Rooman implementation | Backend evidence | Frontend evidence | Tests | Status | Gap |
|---|---|---|---|---|---|---|---|---|
| ZC-I01 | Global & advanced search | Zoho KB — Repository | SQL `ILIKE` + query filters | `GET /api/v1/contracts` (`router.py:284`) | `pages.tsx:65` (`q`, `status`) | `test_contracts.py` | **PARTIALLY IMPLEMENTED** | UI exposes only `q` & `status`; no full-text PDF/clause search |
| ZC-I02 | Saved filters & custom views | Zoho KB — Repository Views | None | None | None | None | **MISSING** | No saved filters or custom repository views |
| ZC-I03 | Contract overview dashboard | Zoho KB — Dashboard | 4 KPI `StatCard`s | `GET /contracts/dashboard` (`router.py:246`) | `pages.tsx:72` | `test_contracts.py`, `pages.test.tsx` | **FULLY IMPLEMENTED** | None |
| ZC-I04 | Contract value & KPI reporting | Zoho KB — Dashboard & Reports | Backend `/analytics` returns `value_by_currency` | `GET /contracts/analytics` (`router.py:357`), `enterprise.py` | `ContractsAnalyticsPanel` (`ContractsEnterprisePanels.tsx:41`) | `test_contracts_enterprise.py` | **PARTIALLY IMPLEMENTED** | `value_by_currency` is fetched by UI but never rendered; no renewal rate KPI |
| ZC-I05 | Contract status & general reports | Zoho KB — Reports | CSV/PDF export for `contracts` | `GET /reports/contracts/export` (`router.py:362`) | `ContractsEnterprisePanels.tsx:114` | `test_contracts_enterprise.py` | **FULLY IMPLEMENTED** | None |
| ZC-I06 | Approval & milestone reports | Zoho KB — Reports | `avg_approval_hours` metric only | `GET /contracts/analytics` | `ContractsAnalyticsPanel` | `test_contracts_enterprise.py` | **PARTIALLY IMPLEMENTED** | No detailed bottleneck / negotiation TAT / milestone report |
| ZC-I07 | Renewal & expiration reports | Zoho KB — Reports | Dashboard count + calendar feed | `GET /dashboard`, `GET /calendar` | `pages.tsx`, `ContractsCalendarPanel` | `test_contracts.py` | **PARTIALLY IMPLEMENTED** | No dedicated exportable renewal/expiration pipeline report |
| ZC-I08 | Obligation reports | Zoho KB — Reports | CSV/PDF export for `obligations` | `GET /reports/obligations/export` (`router.py:362`) | `ContractsEnterprisePanels.tsx:114` | `test_contracts_enterprise.py` | **FULLY IMPLEMENTED** | None |
| ZC-I09 | Clause & counterparty reports | Zoho KB — Reports | CSV/PDF export for `clauses` & `counterparties` | `GET /reports/clauses\|counterparties/export` (`router.py:362`) | `ContractsEnterprisePanels.tsx:114` | `test_contracts_enterprise.py` | **FULLY IMPLEMENTED** | None |
| ZC-I10 | User performance reports | Zoho KB — Reports | None | None | None | None | **MISSING** | No per-owner or per-approver performance metrics |
| ZC-I11 | Calendar view | Zoho KB — Calendar | `GET /contracts/calendar` + `<ul>` list | `router.py:343`, `enterprise.py` | `ContractsCalendarPanel` (`ContractsEnterprisePanels.tsx:167-204`) | `test_contracts_enterprise.py` | **PARTIALLY IMPLEMENTED** | Flat `<ul>` list only; no visual calendar grid, date filters, or contract links |
| ZC-I12 | Custom reports, export & scheduling | Zoho KB — Reports | 5 fixed CSV/PDF exports | `router.py:362-380` | `ContractsEnterprisePanels.tsx:114-126` | `test_contracts_enterprise.py` | **PARTIALLY IMPLEMENTED** | No Excel export, no custom report builder, no scheduled report emails |

### J. Users, Roles and Administration (10 Features)
| ID | Zoho feature | Reference source | Rooman implementation | Backend evidence | Frontend evidence | Tests | Status | Gap |
|---|---|---|---|---|---|---|---|---|
| ZC-J01 | User & role management | Zoho KB — Users & Roles | Tenant members & roles | `tenancy/router.py`, `authorization/catalogue.py` | `MembersPage` (`App.tsx:66`) | Integration suite | **FULLY IMPLEMENTED** | None |
| ZC-J02 | Permission management | Zoho KB — Roles & Permissions | 7 `contract.*` RBAC permissions | `authorization/catalogue.py:25-31`, `_common.py:check_perm` | `Shell.tsx`, `pages.tsx` | `test_contract_rules.py`, `pages.test.tsx` | **FULLY IMPLEMENTED** | None |
| ZC-J03 | Department & team management | Zoho KB — Choice Lists | None | None | None | None | **MISSING** | No departments choice list or team-based contract scoping |
| ZC-J04 | External collaborator access | Zoho KB — Counterparties | `external_vendor` + `ContractShareLink` | `_common.py:scope_contract`, `router.py:910-977` | `ExternalSharePage.tsx` | `test_contracts.py`, `test_contracts_enterprise.py` | **FULLY IMPLEMENTED** | None (note comment leak defect tracked under ZC-D03) |
| ZC-J05 | Organization settings | Zoho KB — Contract Settings | Tenant contract & AI settings | `GET/PUT /tenants/current/settings` (`tenancy/router.py:75-106`) | `SettingsPage.tsx:25-45` | `test_contracts.py` | **PARTIALLY IMPLEMENTED** | `SettingsPage.tsx:166-174` sends `local_only`/`local_first`/`disabled` for AI routing policy, whereas backend requires `private_only`/`cloud_allowed` |
| ZC-J06 | Choice lists & customization | Zoho KB — Choice Lists | Hardcoded constants | `catalogue.py` | `pages.tsx` | `test_contract_rules.py` | **MISSING** | No admin UI/API to customize contract types, termination reasons, or categories |
| ZC-J07 | Admin audit logs | Zoho KB — Admin Audit Logs | `AuditEvent` + `AuditPage` | `audit/router.py:18`, `audit/service.py` | `AuditPage` (`App.tsx:97`) | Integration suite | **FULLY IMPLEMENTED** | None |
| ZC-J08 | User access & download logs | Zoho KB — Activity Logs | Auth + download audit events | `service.py:download_version_document`, `execution.py:download_signature_evidence` | `AuditPage` | `test_contracts.py` | **FULLY IMPLEMENTED** | None |
| ZC-J09 | Contract letter templates | Zoho KB — Amendments & Renewals | `POST /letters/{kind}` | `router.py:996`, `enterprise.py` | `ContractDetailEnterpriseSection.tsx:265` (`renewal?fmt=pdf` only) | `test_contracts_enterprise.py` | **PARTIALLY IMPLEMENTED** | UI only triggers `renewal` in PDF; no amendment/termination letter or DOCX UI |
| ZC-J10 | Contract gain/loss calculation | Zoho KB — Analytics | Manual delta fields | `Contract.estimated_value_delta`, `actual_value_delta` (`0009`) | `ContractDetailEnterpriseSection.tsx` | `test_contracts_enterprise.py` | **PARTIALLY IMPLEMENTED** | Manual fields only; no automated calculation across renewals/amendments |

### K. Integrations and Automation (7 Features)
| ID | Zoho feature | Reference source | Rooman implementation | Backend evidence | Frontend evidence | Tests | Status | Gap |
|---|---|---|---|---|---|---|---|---|
| ZC-K01 | Email integration | Zoho KB — Email | `SmtpMailer` | `execution.py`, `enterprise.py` | None | `test_contracts.py` | **PARTIALLY IMPLEMENTED** | Not wired to all contract events; requires production SMTP relay |
| ZC-K02 | Cloud storage integration | Zoho KB — Integrations | MinIO/S3 object storage only | `shared/storage.py` | None | None | **MISSING** | No Google Drive, WorkDrive, or SharePoint integration |
| ZC-K03 | CRM integration | Zoho What's New — CRM 2.0 | None | None | None | None | **MISSING** | No Zoho CRM / Salesforce / HubSpot integration |
| ZC-K04 | Calendar integration | Zoho KB — Integrations | None | None | None | None | **MISSING** | No iCal / Google Calendar / Outlook sync |
| ZC-K05 | Webhooks & automation (Zoho Flow) | Zoho Flow / Webhooks | `platform/integrations` excludes Contracts | `integrations_router.py` (`/forms` & `/vault` only) | None | None | **MISSING** | Contracts does not emit to `dispatch_integration_webhooks` |
| ZC-K06 | REST API access | Zoho Contracts API v1 | Internal JWT REST API | `contracts/router.py` | N/A | `test_contracts.py` | **PARTIALLY IMPLEMENTED** | External API-key scopes (`integrations_router.py`) do not expose `/contracts` endpoints |
| ZC-K07 | Scheduled actions / background sweeps | Zoho KB — Renewals & Obligations | 60s worker sweep | `workers/runner.py:575,606`, `enterprise.py:1351` | N/A | `test_contracts_enterprise.py` | **FULLY IMPLEMENTED** | None |

### L. AI Capabilities (10 Features)
| ID | Zoho feature | Reference source | Rooman implementation | Backend evidence | Frontend evidence | Tests | Status | Gap |
|---|---|---|---|---|---|---|---|---|
| ZC-L01 | AI contract drafting | Zoho Features — AI Assistant | Deterministic template generator | `POST /contracts/ai/draft` (`router.py:419`), `enterprise.py:1446` | `AiDraftAssistantPanel` (`ContractsEnterprisePanels.tsx:310`) | `test_contracts_enterprise.py` | **PARTIALLY IMPLEMENTED** | Not generative LLM; static template assembly |
| ZC-L02 | AI contract summarization | Zoho KB — AI Assistant | `contract_summary` task in `trust_ai` | `tasks.py:353`, `gateway.py` | `/ai-review` only | `test_contracts_ai.py` | **PARTIALLY IMPLEMENTED** | `AIGateway.execute_job()` never called by `runner.py`; `ApprovedCloudProvider` stubbed without transport; no `ContractDetailPage` trigger |
| ZC-L03 | AI metadata & data extraction | Zoho KB — AI Assistant | `contract_metadata_extraction` task | `tasks.py:364`, `gateway.py` | `/ai-review` only | `test_contracts_ai.py` | **PARTIALLY IMPLEMENTED** | Advisory-only; no worker execution; no `ContractDetailPage` trigger |
| ZC-L04 | AI obligation extraction | Zoho KB — AI Assistant | `contract_obligation_extraction` task | `tasks.py:342`, `gateway.py` | `/ai-review` only | `test_contracts_ai.py` | **PARTIALLY IMPLEMENTED** | Advisory-only (does not create `ContractObligation`); no worker execution |
| ZC-L05 | AI clause ID & missing clauses | Zoho KB — AI Assistant | `RuleBasedContractAnalyzer` + `trust_ai` task | `analysis.py:85`, `tasks.py:308`, `ai_adapter.py:136` | `ContractDetailPage.tsx`, `/ai-review` | `test_contract_rules.py`, `test_contracts_ai.py` | **PARTIALLY IMPLEMENTED** | Deterministic rules / unexecuted `AiJob` queue; no live LLM worker |
| ZC-L06 | AI clause recommendations | Zoho Features — AI Assistant | Keyword heuristic | `GET /ai/recommend-clauses` (`router.py:1034`), `enterprise.py:1487` | `ContractDetailEnterpriseSection.tsx:280` | `test_contracts_enterprise.py` | **PARTIALLY IMPLEMENTED** | Keyword matching only, no live LLM |
| ZC-L07 | AI risk identification | Zoho KB — AI Assistant | 4-phrase check + `contract_risk_summary` | `analysis.py:85`, `tasks.py:331` | `ContractDetailPage.tsx`, `/ai-review` | `test_contract_rules.py`, `test_contracts_ai.py` | **PARTIALLY IMPLEMENTED** | Hardcoded phrases; no live LLM worker |
| ZC-L08 | AI legal language simplification | Zoho KB — AI Assistant | Static phrase-replacement dict | `POST /ai/simplify` (`router.py:1041`), `enterprise.py:1533` | `ContractDetailEnterpriseSection.tsx:296` | `test_contracts_enterprise.py` | **PARTIALLY IMPLEMENTED** | Static dictionary replacement, no live LLM |
| ZC-L09 | AI contract comparison | Zoho KB — AI Assistant | `contract_comparison` task | `tasks.py:320`, `ai_adapter.py` | `/ai-review` only | `test_contracts_ai.py` | **PARTIALLY IMPLEMENTED** | Baseline SHA-256 check only; no live LLM worker or `ContractDetailPage` trigger |
| ZC-L10 | AI interactive Q&A | Zoho KB — AI Assistant | None | None | None | None | **MISSING** | No conversational Q&A on contract documents |

### M. Security and Enterprise Controls (9 Features)
| ID | Zoho feature | Reference source | Rooman implementation | Backend evidence | Frontend evidence | Tests | Status | Gap |
|---|---|---|---|---|---|---|---|---|
| ZC-M01 | Role-based & document-level access | Zoho KB — Roles & Permissions | RBAC + vendor/doc scoping | `authorization/catalogue.py`, `doc_access.py`, `_common.py:scope_contract` | `Shell.tsx`, `pages.tsx`, `ContractDetailPage.tsx` | `test_contract_rules.py`, `test_contracts.py` | **FULLY IMPLEMENTED** | None |
| ZC-M02 | Organization / tenant isolation | Zoho Security | PostgreSQL `ENABLE/FORCE RLS` on all 18 tables | `0004`, `0009`, `0028`, `shared/db.py` | Scoped API | `test_tenant_isolation.py` | **FULLY IMPLEMENTED** | None |
| ZC-M03 | Audit trails | Zoho KB — Activity & Admin Logs | `AuditEvent` with secret stripping | `audit/service.py:14-66` | `AuditPage`, `ContractDetailEnterpriseSection.tsx` | `test_contracts.py` | **FULLY IMPLEMENTED** | None |
| ZC-M04 | Data encryption (at rest & in transit) | Zoho Security | TLS + Vault/KMS envelope crypto | `shared/vault_crypto.py` | HTTPS | `test_vault_crypto.py` | **FULLY IMPLEMENTED** | None |
| ZC-M05 | Secure document storage & malware scan | Zoho Security | Quarantine + `SignatureScanner` + `no-store` | `service.py:upload_version_document`, `download_version_document` | `ContractDetailPage.tsx` | `test_contracts.py` | **FULLY IMPLEMENTED** | None |
| ZC-M06 | Authentication controls (MFA / SSO) | Zoho KB — Security Controls | JWT + MFA/WebAuthn + OIDC/SAML | `platform/identity`, `enterprise_identity` | `SecuritySettingsPage`, `EnterpriseIdentityPage` | `test_vault_slice1_mfa.py`, `test_vault_slice3_enterprise_identity.py` | **FULLY IMPLEMENTED** | None |
| ZC-M07 | Session management | Zoho KB — User Access Logs | Token lifecycle & revocation | `platform/identity` | `App.tsx` | Identity tests | **FULLY IMPLEMENTED** | None |
| ZC-M08 | Data retention & legal hold | Zoho KB — Data Protection | `purge_expired_contracts` honors `LegalHold` | `POST /retention/purge` (`router.py:432`), `enterprise.py` | `ContractsEnterprisePanels.tsx:145` (`dry_run: true` only) | `test_contracts_enterprise.py` | **PARTIALLY IMPLEMENTED** | UI hardcodes `dry_run: true, older_than_days: 365`; `privacy_compliance` blocks `dry_run=false` |
| ZC-M09 | PII classification & export restrictions | Zoho KB — Data Protection | None in Contracts | None | None | None | **MISSING** | No counterparty PII field classification or non-admin export restriction |

---

## 5. Comparison Against Previous Audit (92 Features: 82 Implemented / 10 Partial)

The prior report ([rooman-trust-contracts-enterprise-completion-report.md](file:///c:/Users/Srujan%20Gowda%20N/Downloads/Rooman_Trust_Master_Package_v1.4/rooman-trust-platform/docs/reports/rooman-trust-contracts-enterprise-completion-report.md)) reported **82 Implemented / 10 Partial / 0 Missing (89.13%)** across 92 features. Revalidation shows:

- **Newly Completed (since original 26/30/36 baseline):** Predefined templates (`ZC-C01`), DOCX import/export (`ZC-B02`/`ZC-B03`), Restore previous version (`ZC-B07`), Password-protected external share links (`ZC-D04`), Signed PDF storage (`ZC-F10`), Extensions (`ZC-A14`), Recurring obligation auto-generation (`ZC-G05`), In-app notifications (`ZC-H02`), Renewal/obligation worker sweeps (`ZC-H03`/`ZC-H04`/`ZC-K07`), CSV/PDF reports (`ZC-I05`/`I08`/`I09`), Contract activity history (`ZC-D12`).
- **Previously Marked Complete (82) but Found Incomplete / Broken on Revalidation:**
  - **Delegation (#31 / ZC-E08):** UI calls wrong endpoint (`/actions/delegate` vs `/approvals/{stage_no}/delegate`).
  - **Negotiation Rounds (#38 / ZC-D07) & Summaries (#40 / ZC-D13):** UI hides section when 0 rounds exist (`ContractDetailPage.tsx:725`).
  - **Built-in Rich-Text Editor (#5 / ZC-C12):** Passes `initialText=""` (`ContractDetailEnterpriseSection.tsx:207`).
  - **Parallel Approvals (#27 / ZC-E04):** Backend only; no UI toggle.
  - **Auto-Renewal Rules (#72 / ZC-A15):** Backend only; no UI toggle.
  - **Template Builder (#3 / ZC-C03), Document Assembly (#6 / ZC-C11), Metadata (#8 / ZC-A06), Comments & Replies (#20 / ZC-D11), Track Changes (#21 / ZC-D09), Redlining (#22 / ZC-D08), Fill-Fields (#24 / ZC-D06), Multiple Signers (#43 / ZC-F05), Signer Ordering (#44 / ZC-F04), Obligation Owner (#61 / ZC-G06), Amendments (#68 / ZC-A12), Calendar (#84 / ZC-I11), Retention (#91 / ZC-M08):** All have missing UI controls, missing end-to-end wiring, or placeholder forms.
- **Newly Discovered Capabilities (+52 features):** Contract Intake Forms (`ZC-A05`), Contract Numbering (`ZC-A08`), Contract Hierarchy (`ZC-A04`), Template Preview (`ZC-C04`), MS Word Add-in (`ZC-C13`), Offline Signing (`ZC-F08`), In-Person Signing (`ZC-F07`), Task vs Non-Task Obligations (`ZC-G02`), Approval/Escalation Notifications (`ZC-H05`/`H07`), Saved Views (`ZC-I02`), Departments/Choice Lists (`ZC-J03`/`J06`), Cloud Storage/CRM/Calendar/Webhook Integrations (`ZC-K02`–`K05`), AI Interactive Q&A (`ZC-L10`), PII Classification (`ZC-M09`).
- **Parity Shift:** **89.13% (reported 82/92)** → **34.72% (verified 50/144)**.
