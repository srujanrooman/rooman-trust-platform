# Rooman Trust Contracts — Gap Analysis & Quality Assessment

**Repository:** `srujanrooman/rooman-trust-platform`  
**Audit Date:** 2026-12-16  
**Companion Report:** [rooman-trust-contracts-feature-parity.md](file:///c:/Users/Srujan%20Gowda%20N/Downloads/Rooman_Trust_Master_Package_v1.4/rooman-trust-platform/docs/audits/rooman-trust-contracts-feature-parity.md)

> **Remediation update (2026-12-16):** Sections 1.1–1.8 and the four broken workflows in section 2 (delegation URL, hidden negotiation rounds, blank editor, AI policy values) are addressed by the P0 work — see [contracts-p0-security-remediation.md](contracts-p0-security-remediation.md). `SignPortalPage` fields and raw-UUID inputs (section 2) remain open (P1).

---

## 1. Critical Security, Authorization & Data Integrity Defects

### 1.1 WebSocket `draft_sync` Lacks Edit Permission & HTML Sanitization (`ZC-D01`, `ZC-D02`)
- **Location:** `backend/src/trust/modules/contracts/router.py:1117-1174`
- **Finding:** `WS /api/v1/contracts/{contract_id}/collab` authenticates via `service.get_contract(ctx, p, contract_id)` (requiring only `contract.read`), then broadcasts `draft_sync` payloads containing `body_text` and `rich_html` to all room participants without verifying `contract.edit` and without passing `rich_html` through `sanitize_rich_html`.
- **Impact:** Read-only viewers can broadcast arbitrary HTML/draft overwrites to collaborators' editors. Additionally, `_COLLAB_ROOMS` is process-local memory and fails in multi-worker deployments.

### 1.2 External Share Link Leaks Internal Comments (`ZC-D03`)
- **Location:** `backend/src/trust/modules/contracts/enterprise.py:722-775` (`access_shared_contract`)
- **Finding:** When an external counterparty accesses `/api/v1/contract-shares/{token}/access`, the response includes `ContractComment` rows where `is_external=False` (masking only `author_label` as `"Internal"`).
- **Impact:** Internal legal/commercial review comments are exposed to external counterparties.

### 1.3 `delegate_approval_stage` Missing Role Authorization (`ZC-E08`)
- **Location:** `backend/src/trust/modules/contracts/enterprise.py:868-931`
- **Finding:** `delegate_approval_stage` verifies `contract.approve` and `p.kind == "human"`, but does **not** verify that the caller holds the stage's `required_role` or `tenant_admin`.
- **Impact:** Any user with `contract.approve` can delegate another role's pending approval stage.

### 1.4 Missing `DELETE` Grant on `0004_contracts.py` Tables (`ZC-E03`)
- **Location:** `backend/migrations/versions/20261205_0004_contracts.py:413-415` vs `backend/src/trust/modules/contracts/service.py:964`
- **Finding:** Migration `0004` grants only `SELECT, INSERT, UPDATE` to `trust_app` (omitting `DELETE`), yet `service.py:964` (`_build_approval_stages`) calls `s.delete(old)` on `ContractApproval` when rebuilding approval stages on resubmission.
- **Impact:** Resubmitting a contract with existing approval stages under the `trust_app` DB role can fail with PostgreSQL `permission denied for table contract_approval`.

### 1.5 Missing `EDITABLE_STATUSES` / Frozen State Guards (`ZC-D07`, `ZC-D08`, `ZC-C10`)
- **Location:** `backend/src/trust/modules/contracts/enterprise.py:442-465, 500-561, 1749-1826`
- **Finding:** `create_redline`, `decide_redline`, `update_custom_fields`, `create_negotiation_round`, and `close_negotiation_round` do not enforce `c.status in EDITABLE_STATUSES` (though `decide_redline` skips mutating `ver.body_text` if `ver.frozen`).
- **Impact:** Redlines, custom fields, and negotiation rounds can be mutated on `executed`, `terminated`, or `archived` contracts.

### 1.6 Regex-Based HTML Sanitizer (`ZC-C12`)
- **Location:** `backend/src/trust/modules/contracts/documents.py:318-323` (`sanitize_rich_html`)
- **Finding:** Uses 3 regexes (`_SCRIPT_TAG_RE`, `_EVENT_ATTR_RE`, `_JS_URL_RE`) instead of an HTML parser allowlist (`bleach` / `nh3`).
- **Impact:** Edge-case XSS vectors (`data:`/`vbscript:` URIs, malformed tags, SVG/mathML payloads) are not stripped.

### 1.7 `render_preview` Missing External User Block (`ZC-C04`)
- **Location:** `backend/src/trust/modules/contracts/enterprise.py:167-180`
- **Finding:** `render_preview` checks `contract.read` without blocking `is_external(p)` (unlike `list_templates` and `list_clauses`).

### 1.8 Raw `dict[str, Any]` Payloads Without Pydantic Validation
- **Location:** `backend/src/trust/modules/contracts/router.py` (15+ enterprise endpoints: `delegate`, `collaborators`, `custom-fields`, `redlines`, `share-links`, `extend`, `letters`, `witness-attest`, `negotiation-rounds`, `retention/purge`, `ai/draft`, `ai/simplify`, `notification-preferences`)
- **Impact:** Bypasses FastAPI/Pydantic schema validation, OpenAPI type generation, and strict field bounds.

---

## 2. Broken & Disconnected End-to-End Workflows

| Defect | Frontend Location | Backend Location | Impact |
|---|---|---|---|
| **Wrong delegation URL** | `ContractDetailPage.tsx:271` calls `POST /contracts/{id}/actions/delegate` | `router.py:597` exposes `POST /contracts/{id}/approvals/{stage_no}/delegate` | Approval delegation fails with 404/405 in UI |
| **Hidden Negotiation Rounds** | `ContractDetailPage.tsx:725` gates block on `items.length > 0` | `router.py:1072-1111` | Users cannot create the first negotiation round in UI |
| **Blank Rich Editor** | `ContractDetailEnterpriseSection.tsx:207` passes `initialText=""` | `ContractVersion.body_text` | Editor opens empty instead of loading current version text |
| **AI Routing Policy mismatch** | `SettingsPage.tsx:166-174` sends `local_only`/`local_first`/`disabled` | `tenancy/service.py:510` requires `private_only`/`cloud_allowed` | Saving AI routing policy from Settings fails validation |
| **`SignPortalPage` unrendered fields** | `SignPortalPage.tsx:23-30, 160-164` ignores `session.fields` & `expires_at` | `platform/sign/router.py` | Dynamic signer fields are never displayed or submitted |
| **Raw UUIDs in UI** | `ContractDetailPage.tsx:401-438, 832-888` | `collaborators`, `delegate` | Users must type raw user UUIDs; no member picker |

---

## 3. Quality Gaps in `FULLY IMPLEMENTED` Features

Even among the **50 features** marked `FULLY IMPLEMENTED`, several have non-blocking quality, validation, or usability gaps:
- **Predefined Templates (`ZC-C01`):** Only 4 templates seeded vs Zoho Contracts' 14 standard templates.
- **Extensions (`ZC-A14`):** `POST /contracts/{id}/extend` accepts raw `dict[str, Any]` instead of a Pydantic schema.
- **Retention Purge (`ZC-M08`):** Backend `purge_expired_contracts` works, but UI hardcodes `dry_run: true, older_than_days: 365`.
- **Optimistic Locking:** Only `autosave_version` (`expected_content_sha256`) uses optimistic locking; other mutating endpoints (`update_contract`, `create_version`, `transition`) lack version/ETag concurrency checks.

---

## 4. Backend-Only & Unwired Capabilities

1. **Backend-Only Features (3):**
   - `ZC-A15` Automatic renewal rules (`Contract.auto_renew`, `auto_renew_term_days`, `workers/runner.py` sweep — no UI toggle).
   - `ZC-C04` Template preview (`POST /contract-templates/{id}/preview` — no UI).
   - `ZC-E04` Parallel approvals (`approval_mode="parallel"` in `service.py` — no UI toggle).
2. **Backend Endpoints/Fields Missing Frontend UI:**
   - `POST /contracts/{id}/clauses` & rendering `c.clauses`
   - `POST /contracts/{id}/comments/{id}/resolve` & threaded `parent_comment_id` replies
   - `POST /contracts/{id}/obligations/{id}/evidence` file upload
   - `POST /contracts/{id}/letters/{kind}` for `amendment`/`termination` & `fmt=docx`
   - `POST /contracts` fields: `parent_contract_id`, `relationship_kind`, `start_on`, `end_on`, `renewal_on`, `notice_days`, `clause_library_item_ids`, multiple `parties`, `value_currency`
   - `POST /send-for-signature` fields: `signing_order`, multiple `signers`, `role`
   - `PUT /notification-preferences` fields: `in_app_enabled`, `renewal_days_before`, `obligation_days_before`, `approval_reminders`
   - `GET /contracts` filters: `vendor_id`, `contract_type`, `expiring_within_days`, `vendor_status_flag`

---

## 5. External Integration & AI Execution Gaps

- **E-Signature Providers (`ZC-F02`):** `execution.py:46` hardcodes `SIGNATURE_PROVIDER = SandboxSignatureAdapter()`. `WebhookHttpSignatureAdapter` is never instantiated, and no Zoho Sign, DocuSign, or Adobe Sign adapter exists. `rooman_sign` works when `settings.signature_provider == "rooman_sign"`, but defaults to `"sandbox"`.
- **AI Job Execution (`ZC-L02`–`ZC-L09`):** `AIGateway.execute_job()` (`trust_ai/gateway.py:662-1097`) is **never called** by `workers/runner.py` (no `ai.job.requested` consumer exists). `ApprovedCloudProvider` (`trust_ai/providers.py:460-473`) raises `ProviderUnavailableError` unless a custom `httpx.AsyncBaseTransport` is injected and hardcodes `base_url = "https://api.cloud.invalid"`.
- **Platform Integrations (`ZC-K02`–`ZC-K06`):** `platform/integrations` only serves `/forms` and `/vault`; Contracts does not emit to `dispatch_integration_webhooks`, has no external API-key endpoints, and has no CRM, Cloud Storage, or Calendar sync.

---

## 6. Test Coverage Gaps

- **Integration Tests Skipped Without Docker:** All 13 tests in `tests/integration/test_contracts*.py` require Docker/PostgreSQL (`testcontainers`) and were skipped in the local sandbox run.
- **Missing Automated Tests For:**
  - `ContractNegotiationRound` (`0028`) endpoints and UI
  - `ContractDetailPage` version compare/restore, DOCX import/export, delegation, redlines, share links, collaborators, obligations CRUD, and witness attestation in `pages.test.tsx` and `e2e/vendor-to-contract.spec.ts`
  - `ExternalSharePage` and `SignPortalPage` end-to-end flows
  - WebSocket `draft_sync` permission enforcement and XSS sanitization
