# Rooman Trust Forms vs. Zoho Forms — Complete Feature Gap Audit

> **Slice 1–3 Implementation Update (2026-12-07):**
> - **Slice 1 & Slice 2 (`0011`, `0012`):** Implemented drag-and-drop builder, multi-page forms, public links, QR/embed, CSV/PDF exports, Rooman Mail notifications, form webhooks, multi-level approvals, analytics/reports, Vault sensitive-field encryption, retention purge, and AI form generation/document extraction.
> - **Slice 3 (`0013`):**
>   - **Payments & Order Forms (`PARTIAL` for live gateways / `IMPLEMENTED` for core order & mock adapter):** Implemented `PaymentProvider` adapter interface, `form_payment_order` & `form_payment_event` RLS tables, line-item calculation, idempotency keys, HMAC webhook verification, receipt generation, reconciliation, and `MockLocalPaymentAdapter` (`simulated: true`). Live Stripe/Razorpay gateways remain `PARTIAL` until environment API/webhook secrets are configured.
>   - **Integrations, REST API & Prefill (`IMPLEMENTED`):** Implemented reusable `trust.platform.integrations` (`platform_api_key`, `platform_integration_webhook`, `platform_webhook_delivery`), `X-API-Key` scoped REST API, signed webhooks with replay protection (`t=<epoch>,v1=<hmac>`, `X-Rooman-Event-Id`), field mapping, dynamic prefill from `AppUser`/`Vendor`/`Contract`, and HMAC-signed prefill tokens.
>   - **Quizzes & Scoring (`IMPLEMENTED`):** Implemented `form_quiz_attempt`, server-side grading, pass thresholds, attempt limits, and `strip_quiz_secrets` answer-key protection for respondents.
>   - **Timers & Advanced Behaviour (`IMPLEMENTED`):** Implemented server-side `started_at`/`expires_at` enforcement on draft/submit, countdown timer UI, and `client_submission_id` duplicate prevention.
>   - **Multilingual & RTL (`IMPLEMENTED`):** Implemented per-form `i18n` configuration, language switcher, and `dir="rtl"` layout preserving form answers across language switches.
>   - **Mobile & Offline Foundations (`PARTIAL`):** Implemented responsive mobile layout, `localStorage` draft persistence, conflict detection, and offline submission queue with `client_submission_id` deduplication; offline file attachments are explicitly blocked and require connectivity.
>   - **Portal & Domain Administration (`PARTIAL`):** Implemented tenant-scoped `form_portal_config`, public `/api/v1/public/portal/{slug}`, and DNS TXT verification (`_rooman-verify.<domain>`). Automatic ACME/TLS reverse-proxy provisioning remains `PARTIAL` (`dns_verified_tls_pending`) until external DNS/reverse proxy is configured.
> - **Slices 1–3 Security & Integration Verification (2026-12-08):** Verified cross-tenant RLS/authz (`404` on foreign IDs including `list_submission_comments`), SSRF protection (DNS resolution, IPv4/IPv6 private/loopback/link-local, IPv4-mapped IPv6, `follow_redirects=False`), server-side payment catalog pricing & webhook `amount_minor`/`currency` checks, `mock_local` disabled in `production`, public webhook sensitive-field redaction, quiz secret stripping, server-side timers, and legal-hold retention purge blocking.

**Audit Date:** 2026-12-07  
**Repository:** `rooman-trust-platform` (`main` branch)  
**Scope:** Read-only code-verified audit of Rooman Trust Forms (`backend/src/trust/modules/forms/`, `apps/web/src/modules/forms/`, `backend/migrations/versions/20261206_0005_forms.py`, platform shared services, and Forms tests) against all 277 Zoho Forms capabilities.

---

## A. Executive Summary

| Metric | Count | Percentage |
|---|---:|---:|
| **Total Features Audited** | **277** | **100.00%** |
| **IMPLEMENTED** | **43** | **15.52%** |
| **PARTIAL** | **34** | **12.27%** |
| **MISSING** | **200** | **72.20%** |
| **NEEDS VERIFICATION** | **0** | **0.00%** |

**Overall Implementation Percentage (`IMPLEMENTED / TOTAL * 100`):** **`15.52%`** (`43 / 277`).

Rooman Trust Forms is a **secure, multi-tenant, version-pinned compliance & vendor-intake forms engine** with RLS isolation, ReDoS-safe regexes, JSON AST conditional logic, quarantined/scanned file attachments, four-eyes review, and backend advisory AI integration. However, it is **not yet a general-purpose external/commercial form builder** like Zoho Forms: it lacks public/anonymous links, drag-and-drop authoring, payments, webhooks/integrations, email notifications, multi-level approvals, analytics/exports, and signature/quiz/mobile-offline features.

---

## B. Category-Wise Coverage

| Category | Total | Implemented | Partial | Missing | Needs Verification | Implemented % |
|---|---:|---:|---:|---:|---:|---:|
| A. Form builder and field types | 30 | 8 | 4 | 18 | 0 | 26.67% |
| B. Conditional logic and dynamic forms | 13 | 3 | 2 | 8 | 0 | 23.08% |
| C. Form design and customization | 19 | 1 | 3 | 15 | 0 | 5.26% |
| D. Sharing and publishing | 18 | 3 | 3 | 12 | 0 | 16.67% |
| E. Submission management | 20 | 7 | 1 | 12 | 0 | 35.00% |
| F. Approval workflows | 16 | 4 | 3 | 9 | 0 | 25.00% |
| G. Automation and notifications | 16 | 1 | 0 | 15 | 0 | 6.25% |
| H. Payments and order management | 16 | 0 | 0 | 16 | 0 | 0.00% |
| I. Integrations and APIs | 16 | 3 | 0 | 13 | 0 | 18.75% |
| J. Reports and analytics | 23 | 1 | 2 | 20 | 0 | 4.35% |
| K. Mobile and field data collection | 18 | 1 | 3 | 14 | 0 | 5.56% |
| L. Security, privacy and compliance | 26 | 6 | 8 | 12 | 0 | 23.08% |
| M. AI capabilities | 12 | 0 | 2 | 10 | 0 | 0.00% |
| N. Advanced features | 19 | 0 | 0 | 19 | 0 | 0.00% |
| O. Account and team administration | 15 | 5 | 3 | 7 | 0 | 33.33% |
| **Total** | **277** | **43** | **34** | **200** | **0** | **15.52%** |

---

## C. Complete Feature Matrix (All 277 Features)

### Category A: Form builder and field types (1–30)

| ID | Feature | Status | Evidence (Frontend / Backend / Endpoint / DB / Tests) | Notes (What Works vs. Missing) |
|---:|---|---|---|---|
| 1 | Drag-and-drop form builder | MISSING | `apps/web/src/modules/forms/FormBuilderPage.tsx` | Uses `Add Section` / `Add Field` buttons only; no drag-and-drop or field reordering. |
| 2 | AI form generation | MISSING | `backend/src/trust/modules/forms/ai_adapter.py` | Only submission/validation advisory tasks exist; no prompt-to-schema generator. |
| 3 | Basic text fields | IMPLEMENTED | `FormBuilderPage.tsx`, `FormSubmitPage.tsx`, `schema.py` (`text`, `textarea`), `test_form_schema.py` | Single-line `text` and multi-line `textarea` with length/pattern constraints. |
| 4 | Number fields | IMPLEMENTED | `FormBuilderPage.tsx`, `FormSubmitPage.tsx`, `schema.py` (`number`), `test_form_schema.py` | Numeric validation (`int`/`float`, rejects `bool`) with `min_value`/`max_value`. |
| 5 | Email fields | IMPLEMENTED | `FormBuilderPage.tsx`, `FormSubmitPage.tsx`, `schema.py` (`email`), `test_form_schema.py` | Regex `_EMAIL_RE` and max length `320` enforced. |
| 6 | Phone fields | MISSING | `schema.py` (`FIELD_TYPES`) | No dedicated `phone` field type or country-code input; only generic `text` + regex. |
| 7 | Address fields | MISSING | `schema.py` (`FIELD_TYPES`) | No composite structured address field. |
| 8 | Date and time fields | PARTIAL | `FormSubmitPage.tsx`, `schema.py` (`date`) | ISO `date` (`YYYY-MM-DD`) works; no `time` or `datetime` field types. |
| 9 | Dropdown fields | IMPLEMENTED | `FormBuilderPage.tsx`, `FormSubmitPage.tsx`, `schema.py` (`select`), `pages.test.tsx` | `<select>` dropdown validated against `constraints.options`. |
| 10 | Radio buttons | MISSING | `schema.py` (`FIELD_TYPES`) | No `radio` field type; single-choice renders only as dropdown `select`. |
| 11 | Checkboxes | IMPLEMENTED | `FormSubmitPage.tsx`, `schema.py` (`boolean`, `multiselect`), `pages.test.tsx` | Renders single checkbox (`boolean`) and checkbox group (`multiselect`). |
| 12 | Multiple-choice fields | IMPLEMENTED | `FormBuilderPage.tsx`, `FormSubmitPage.tsx`, `schema.py` (`select`, `multiselect`) | Options up to `MAX_FIELD_OPTIONS = 100` validated server-side and client-side. |
| 13 | File upload fields | IMPLEMENTED | `FormSubmitPage.tsx`, `AttachmentPanel.tsx`, `attachments.py`, `POST /api/v1/form-submissions/{id}/attachments`, `form_attachment` (`0005`), `test_forms_attachments.py` | Quarantine -> malware scan -> release -> download workflow. |
| 14 | Image upload fields | PARTIAL | `attachments.py`, `FormSubmitPage.tsx` | General `file` upload accepts images, but no image-only field, preview, or cropper. |
| 15 | Signature fields | MISSING | `schema.py` (`FIELD_TYPES`), `platform/sign/` | No `signature` field in Forms (`Rooman Sign` exists in `platform/sign` but is not wired to Forms). |
| 16 | Subform and repeatable fields | MISSING | `schema.py` | Flat section/field schema only; no nested repeatable subforms. |
| 17 | Grid fields | MISSING | `schema.py` | No matrix/grid field type. |
| 18 | Large List fields | MISSING | `schema.py` (`MAX_FIELD_OPTIONS = 100`) | Hard-capped at 100 options; no searchable/paginated large list. |
| 19 | Formula and calculation fields | MISSING | `schema.py` | No calculated/formula field type or evaluator. |
| 20 | Section and heading elements | PARTIAL | `schema.py` (`sections`), `FormBuilderPage.tsx` | Named `sections` (`key`, `title`) exist; no standalone heading/rich-text display blocks. |
| 21 | Divider and spacer elements | MISSING | `schema.py` | No layout divider or spacer elements. |
| 22 | Page-break elements | MISSING | `schema.py` | Single-page rendering only; no page-break elements. |
| 23 | Banner and PDF Embed fields | MISSING | `schema.py` | No banner or embedded PDF viewer field. |
| 24 | Field aliases and properties | PARTIAL | `schema.py`, `FormBuilderPage.tsx` | `key`, `label`, `required`, `help_text` in schema; `help_text` lacks builder input; no aliases. |
| 25 | Default and prefilled values | MISSING | `schema.py`, `FormSubmitPage.tsx` | No `default_value` property or URL/API prefill. |
| 26 | Mandatory fields | IMPLEMENTED | `schema.py`, `FormBuilderPage.tsx`, `FormSubmitPage.tsx`, `test_form_schema.py` | Static `required` and conditional `required_when` enforced on client and server. |
| 27 | Field-level validation | IMPLEMENTED | `schema.py` (`_validate_field_value`), `conditions.ts`, `test_form_schema.py` | `min_length`, `max_length`, `min_value`, `max_value`, `pattern`, email/date/options. |
| 28 | Custom validation rules | PARTIAL | `schema.py` (`_validate_safe_regex`) | ReDoS-safe `pattern` regex supported; no custom expressions or custom error text. |
| 29 | Multi-page forms | MISSING | `FormSubmitPage.tsx`, `schema.py` | All visible sections render on one page. |
| 30 | Welcome and verification pages | MISSING | `FormSubmitPage.tsx` | Opens directly into the form; no welcome or verification page. |

### Category B: Conditional logic and dynamic forms (31–43)

| ID | Feature | Status | Evidence | Notes |
|---:|---|---|---|---|
| 31 | Field show/hide rules | IMPLEMENTED | `schema.py` (`visible_when`), `ConditionEditor` (`FormBuilderPage.tsx`), `conditions.ts`, `test_form_schema.py` | Cycle-checked JSON AST hides/shows fields and omits hidden answers. |
| 32 | Form-level rules | PARTIAL | `schema.py` | Field `visible_when`/`required_when` exist; no form-level redirect/thank-you/action rules. |
| 33 | Page navigation rules | MISSING | `schema.py` | No multi-page navigation. |
| 34 | Conditional skip logic | PARTIAL | `schema.py` (`validate_submission_answers`) | Hidden fields are skipped during validation, but no multi-page skip. |
| 35 | Conditional redirection | MISSING | `FormSubmitPage.tsx` | No post-submit redirect URLs. |
| 36 | AND/OR conditions | IMPLEMENTED | `schema.py` (`all`/`any` combinators), `FormBuilderPage.tsx`, `test_form_schema.py` | Bounded depth-6 `all` and `any` AST combinators. |
| 37 | Choice-based rules | IMPLEMENTED | `schema.py` (`CONDITION_OPS`), `conditions.ts` | `eq`, `neq`, `in`, `not_in`, `contains` against choice/boolean values. |
| 38 | Dynamic field values | MISSING | `schema.py` | No rule-driven `set_value` actions. |
| 39 | Conditional calculations | MISSING | `schema.py` | No calculations. |
| 40 | Prefill from existing information | MISSING | `submissions.py`, `FormSubmitPage.tsx` | Only existing draft answers load; no prefill from vendor/user/contract records. |
| 41 | Webhook-based prefill | MISSING | `forms/` | No outbound prefill webhook calls. |
| 42 | Conditional thank-you messages | MISSING | `FormSubmitPage.tsx` | No customizable or conditional thank-you messages. |
| 43 | Conditional workflow triggers | MISSING | `forms/events.py` | Outbox emits lifecycle events, no rule-based conditional workflow triggers. |

### Category C: Form design and customization (44–62)

| ID | Feature | Status | Evidence | Notes |
|---:|---|---|---|---|
| 44 | Custom themes | MISSING | `apps/web/src/modules/forms/` | Uses global Rooman Trust theme only; no per-form themes. |
| 45 | Theme editor | MISSING | `FormBuilderPage.tsx` | No theme editor UI. |
| 46 | Custom CSS | MISSING | `FormBuilderPage.tsx` | No custom CSS support. |
| 47 | Company logo and brand colors | PARTIAL | `apps/web/src/components/Shell.tsx` | Global Rooman Trust logo/brand colors in Shell, not per-form customizable. |
| 48 | Custom fonts | MISSING | `apps/web/src/modules/forms/` | Global `Mona Sans` only. |
| 49 | Responsive layouts | IMPLEMENTED | `FormsPage.tsx`, `FormBuilderPage.tsx`, `FormSubmitPage.tsx`, `e2e/forms.spec.ts` | Tailwind responsive grids verified at `375x812` mobile viewport. |
| 50 | Custom domains and subdomains | MISSING | `backend/`, `apps/web/` | Single app domain (`TRUST_APP_BASE_URL`). |
| 51 | Custom form URLs | MISSING | `App.tsx` (`/forms/:id/submit`) | UUID-based internal route only; no vanity slugs. |
| 52 | Custom success messages | MISSING | `FormSubmitPage.tsx` | Fixed status banner only. |
| 53 | Custom error messages | PARTIAL | `schema.py`, `FormSubmitPage.tsx` | Structured field-level 422 messages exist; authors cannot customize error strings. |
| 54 | Custom thank-you pages | MISSING | `FormSubmitPage.tsx` | No custom thank-you page builder. |
| 55 | Custom redirects | MISSING | `FormSubmitPage.tsx` | No post-submit URL redirect. |
| 56 | Multilingual forms | MISSING | `schema.py`, `apps/web/src/modules/forms/` | English-only single-locale schema. |
| 57 | Translation support | MISSING | `apps/web/` | No i18n framework or form translation tables. |
| 58 | Right-to-left language support | MISSING | `apps/web/` | No `dir="rtl"` or RTL styling. |
| 59 | Accessibility and WCAG support | PARTIAL | `FormsPage.tsx`, `FormSubmitPage.tsx`, `Shell.test.tsx` | Semantic labels, `role="alert"`/`status`, keyboard focus; no formal WCAG 2.1 AA audit. |
| 60 | PDF layout editor | MISSING | `forms/` | No PDF template/layout editor. |
| 61 | Custom PDF generation | MISSING | `forms/` | No PDF generation for form submissions. |
| 62 | Personalized document generation | MISSING | `forms/` | No merge/document generation in Forms. |

### Category D: Sharing and publishing (63–80)

| ID | Feature | Status | Evidence | Notes |
|---:|---|---|---|---|
| 63 | Public form links | MISSING | `forms/router.py` (`get_principal`) | All Forms endpoints require authenticated JWT principal. |
| 64 | Private form sharing | IMPLEMENTED | `service.py` (`audience`: `internal`, `external`, `both`), `test_forms_builder.py` | Scopes published forms to authenticated internal users or `external_vendor` users. |
| 65 | Email sharing | MISSING | `FormsPage.tsx`, `forms/` | No send-form-link-by-email feature. |
| 66 | Website embedding | MISSING | `forms/` | No public embed endpoint or CSP frame-ancestors allowance (`frame-ancestors 'none'`). |
| 67 | iFrame embedding | MISSING | `api/app.py` (`X-Frame-Options: DENY`) | Explicitly blocked by security headers. |
| 68 | HTML embed code | MISSING | `FormBuilderPage.tsx` | No embed snippet generator. |
| 69 | Embed buttons and links | MISSING | `FormBuilderPage.tsx` | Not implemented. |
| 70 | QR-code generation | MISSING | `forms/` | Not implemented. |
| 71 | Branded QR codes | MISSING | `forms/` | Not implemented. |
| 72 | Social sharing | MISSING | `forms/` | Not implemented. |
| 73 | Custom-domain publishing | MISSING | `forms/` | Not implemented. |
| 74 | Form availability controls | PARTIAL | `service.py` (`status`: `draft`, `published`, `archived`) | Manual publish/archive works; no scheduled open/close dates or response limits. |
| 75 | Enable and disable forms | IMPLEMENTED | `service.py` (`publish_form`, `archive_form`), `POST /forms/{id}/publish`, `POST /forms/{id}/archive` | Archived forms reject new/updated submissions; publish enables submissions. |
| 76 | Form ownership management | PARTIAL | `models.py` (`Form.created_by`) | Tracks creator UUID; no ownership transfer or per-form collaborator ACL. |
| 77 | Form folders | MISSING | `models.py` (`Form`) | Flat list with `category` string only; no folder hierarchy. |
| 78 | Folder sharing | MISSING | `models.py` | No folders. |
| 79 | Form duplication | IMPLEMENTED | `service.py` (`clone_from_template`), `POST /forms/{id}/clone`, `FormsPage.tsx`, `test_forms_builder.py` | Clones non-archived `is_template=True` forms into a new draft. |
| 80 | Submission confirmation and verification pages | PARTIAL | `FormSubmitPage.tsx` | Displays submission status after submit; no customizable confirmation or OTP verification page. |

### Category E: Submission management (81–100)

| ID | Feature | Status | Evidence | Notes |
|---:|---|---|---|---|
| 81 | Centralized submission inbox | IMPLEMENTED | `SubmissionsPage.tsx`, `submissions.py` (`list_submissions`), `GET /api/v1/form-submissions` | Role-scoped inbox for internal reviewers and vendor submitters. |
| 82 | List and tabular views | IMPLEMENTED | `SubmissionsPage.tsx` | Tabular list with status badges and `Open` links. |
| 83 | Search submissions | MISSING | `SubmissionsPage.tsx`, `submissions.py` | No keyword/full-text search across answers. |
| 84 | Filter submissions | IMPLEMENTED | `SubmissionsPage.tsx`, `GET /api/v1/form-submissions` | Filters by `status`, `form_id`, `vendor_id`. |
| 85 | Custom filters | MISSING | `SubmissionsPage.tsx` | No saved or answer-field filters. |
| 86 | Sorting | MISSING | `submissions.py` (`created_at.desc(), id.desc()`) | Fixed sort order; no user-selectable sorting. |
| 87 | Kanban views | MISSING | `SubmissionsPage.tsx` | Table view only. |
| 88 | Individual submission details | IMPLEMENTED | `SubmissionDetailPage.tsx`, `GET /api/v1/form-submissions/{id}`, `test_forms_submissions.py` | Answers, attachments, and lifecycle history timeline. |
| 89 | Edit submissions with permission controls | PARTIAL | `submissions.py` (`update_submission_draft`), `PUT /form-submissions/{id}/draft` | Submitters can edit `draft` and `returned_for_changes`; reviewers cannot edit submitted records. |
| 90 | Assign submissions to team members | MISSING | `models.py` (`FormSubmission`) | No `assignee_id` or assignment endpoint. |
| 91 | Convert submissions into tasks | MISSING | `forms/` | No task entity or conversion. |
| 92 | Record change history | IMPLEMENTED | `models.py` (`FormSubmissionHistory`), migration `0005` (`trg_form_submission_history_immutable`) | Append-only DB-trigger-protected status/reason history. |
| 93 | Audit history | IMPLEMENTED | `_common.py` (`audit_event`), `platform/audit/router.py` (`GET /api/v1/audit-events`) | Every form/submission/attachment mutation emits an `AuditEvent`. |
| 94 | CSV exports | MISSING | `forms/router.py`, `SubmissionsPage.tsx` | No CSV export endpoint or button. |
| 95 | PDF exports | MISSING | `forms/router.py` | No bulk PDF export. |
| 96 | Individual submission PDF downloads | MISSING | `forms/router.py`, `SubmissionDetailPage.tsx` | No single-submission PDF generator. |
| 97 | Scheduled reports | MISSING | `forms/` | No scheduled report jobs. |
| 98 | Attachment management | IMPLEMENTED | `attachments.py`, `AttachmentPanel.tsx`, `test_forms_attachments.py` | Quarantine, malware scan, retry (max 5), stuck-quarantine listing, released download. |
| 99 | Folder and ownership administration | MISSING | `forms/` | No folders or ownership transfer. |
| 100 | Retention and deletion management | MISSING | `forms/`, `modules/privacy_compliance/` | `privacy_compliance` exists at platform level but is not wired to delete/purge `form_submission` rows. |

### Category F: Approval workflows (101–116)

| ID | Feature | Status | Evidence | Notes |
|---:|---|---|---|---|
| 101 | Single-level approvals | IMPLEMENTED | `submissions.py` (`review_submission`), `POST /form-submissions/{id}/review`, `test_forms_submissions.py` | Single human `form.review` decision with mandatory 4-eyes check. |
| 102 | Multi-level approvals | MISSING | `models.py`, `submissions.py` | No multi-stage approval table or workflow. |
| 103 | Hierarchical approvals | MISSING | `submissions.py` | No org-hierarchy routing. |
| 104 | Sequential approvals | MISSING | `submissions.py` | Single decision only. |
| 105 | Conditional approval routing | MISSING | `submissions.py` | No rule-based approver routing. |
| 106 | Multiple-choice approval routing | MISSING | `submissions.py` | Not implemented. |
| 107 | Approver assignment | MISSING | `submissions.py` | Any `form.review` human (except submitter) can review. |
| 108 | Delegated approvals | MISSING | `submissions.py` | No delegation model or endpoint. |
| 109 | Approve and reject actions | IMPLEMENTED | `submissions.py` (`accepted`, `rejected`), `SubmissionDetailPage.tsx`, `pages.test.tsx` | Transitions submission to terminal `accepted` or `rejected` (reason required on reject). |
| 110 | Approval comments | PARTIAL | `submissions.py` (`reason`) | Single `reason` string on review decision; no threaded comments. |
| 111 | Review and resubmission | IMPLEMENTED | `submissions.py` (`returned_for_changes`), `SubmissionDetailPage.tsx`, `e2e/forms.spec.ts` | Reviewer returns submission with reason; submitter edits and resubmits. |
| 112 | Approval notifications | PARTIAL | `submissions.py`, `events.py` | Emits `OutboxEvent` and logs `form.event_processed`, but does not send email/push notifications. |
| 113 | Actions after approval | MISSING | `submissions.py` | No configurable webhooks, emails, or record creation after approval. |
| 114 | Actions after rejection | MISSING | `submissions.py` | No configurable post-rejection automations. |
| 115 | Mobile approvals | PARTIAL | `SubmissionDetailPage.tsx` | Responsive web review UI works on mobile browsers; no native mobile approval app. |
| 116 | Approval history and audit records | IMPLEMENTED | `FormSubmissionHistory`, `AuditEvent`, `SubmissionDetailPage.tsx` | Full immutable history & audit trail. |

### Category G: Automation and notifications (117–132)

| ID | Feature | Status | Evidence | Notes |
|---:|---|---|---|---|
| 117 | Automated email notifications | MISSING | `forms/events.py` | Only writes `form.event_processed` audit event; never invokes `ctx.mailer`. |
| 118 | Respondent confirmation emails | MISSING | `submissions.py` | No email sent to submitter on submit. |
| 119 | Internal notifications | MISSING | `forms/events.py` | No email/in-app alert sent to reviewers. |
| 120 | Conditional email workflows | MISSING | `forms/` | Not implemented. |
| 121 | Custom email templates | MISSING | `forms/` | Not implemented. |
| 122 | SMS notifications | MISSING | `backend/src/trust/` | No SMS provider/adapter. |
| 123 | WhatsApp notifications | MISSING | `backend/src/trust/` | No WhatsApp provider/adapter. |
| 124 | Push notifications | MISSING | `backend/src/trust/`, `apps/web/` | No web/mobile push. |
| 125 | Task assignment | MISSING | `forms/` | No task system. |
| 126 | Webhook delivery | MISSING | `forms/` | Internal `OutboxEvent` / RabbitMQ only; no customer-configured outbound webhooks. |
| 127 | External data routing | MISSING | `forms/` | Not implemented. |
| 128 | Conditional redirects | MISSING | `FormSubmitPage.tsx` | Not implemented. |
| 129 | Automated document generation | MISSING | `forms/` | Not implemented. |
| 130 | Save and resume forms | IMPLEMENTED | `FormSubmitPage.tsx`, `submissions.py` (`create_submission`, `update_submission_draft`) | Drafts saved in DB and resumable by submitter/vendor. |
| 131 | Scheduled report delivery | MISSING | `forms/` | Not implemented. |
| 132 | Email delivery tracking and failure handling | MISSING | `forms/` | Forms does not send emails (though platform `SmtpMailer` has retry/bounce handling). |

### Category H: Payments and order management (133–148)

| ID | Feature | Status | Evidence | Notes |
|---:|---|---|---|---|
| 133 | Online payment collection | MISSING | `backend/src/trust/` | No payment endpoints, models, or providers exist anywhere in the repo. |
| 134 | Payment gateway integration architecture | MISSING | `backend/src/trust/` | No payment port or adapter. |
| 135 | Payment processing | MISSING | `backend/src/trust/` | Not implemented. |
| 136 | Product and service selection | MISSING | `schema.py` | No product/catalog field. |
| 137 | Quantity selection | MISSING | `schema.py` | No quantity widget. |
| 138 | Order forms | MISSING | `forms/` | Not implemented. |
| 139 | Price calculations | MISSING | `forms/` | Not implemented. |
| 140 | Formula-based pricing | MISSING | `forms/` | Not implemented. |
| 141 | Discounts | MISSING | `forms/` | Not implemented. |
| 142 | Coupon codes | MISSING | `forms/` | Not implemented. |
| 143 | Payment confirmation emails | MISSING | `forms/` | Not implemented. |
| 144 | Order summaries | MISSING | `forms/` | Not implemented. |
| 145 | Invoice generation | MISSING | `forms/` | Not implemented. |
| 146 | Receipt generation | MISSING | `forms/` | Not implemented. |
| 147 | Payment status tracking | MISSING | `forms/` | Not implemented. |
| 148 | Inventory or quantity availability controls | MISSING | `forms/` | Not implemented. |

### Category I: Integrations and APIs (149–164)

| ID | Feature | Status | Evidence | Notes |
|---:|---|---|---|---|
| 149 | REST API | IMPLEMENTED | `forms/router.py`, `test_forms_api.py` | 21 OpenAPI-documented REST endpoints under `/api/v1`. |
| 150 | API-based form operations | IMPLEMENTED | `forms/router.py` (routes 1–9) | Create, list, get, update, draft, version, publish, archive, clone. |
| 151 | API-based submission operations | IMPLEMENTED | `forms/router.py` (routes 10–21) | Create, list, get, draft, submit, review, attachment upload/download/retry. |
| 152 | Webhook event delivery | MISSING | `forms/` | No outbound HTTP webhook subscriptions for external consumers. |
| 153 | Dynamic prefill integrations | MISSING | `forms/` | Not implemented. |
| 154 | CRM field mapping | MISSING | `forms/` | Not implemented. |
| 155 | External application data routing | MISSING | `forms/` | Not implemented. |
| 156 | Integration framework | MISSING | `forms/` | Only internal `OutboxEvent` / RabbitMQ event bus; no external connector framework. |
| 157 | Zoho ecosystem integration equivalents | MISSING | `forms/` | Not implemented. |
| 158 | Google Sheets integration | MISSING | `backend/src/trust/` | Not implemented. |
| 159 | Google Drive integration | MISSING | `backend/src/trust/` | Not implemented (uses internal MinIO/S3). |
| 160 | Microsoft 365 integration | MISSING | `backend/src/trust/` | Not implemented. |
| 161 | Microsoft Teams integration | MISSING | `backend/src/trust/` | Not implemented. |
| 162 | Outlook Calendar integration | MISSING | `backend/src/trust/` | Not implemented. |
| 163 | Zapier-style integration support | MISSING | `backend/src/trust/` | Not implemented. |
| 164 | Custom integration support | MISSING | `forms/` | No custom HTTP action/connector builder. |

### Category J: Reports and analytics (165–187)

| ID | Feature | Status | Evidence | Notes |
|---:|---|---|---|---|
| 165 | Submission reports | MISSING | `apps/web/src/modules/forms/` | No report builder or analytics view. |
| 166 | Custom reports | MISSING | `forms/` | Not implemented. |
| 167 | List reports | PARTIAL | `SubmissionsPage.tsx` | Filtered submission table exists; no saved/shareable report definition. |
| 168 | Kanban reports | MISSING | `SubmissionsPage.tsx` | Not implemented. |
| 169 | Filtering and sorting reports | MISSING | `submissions.py` | Only basic list filters, no sorting or report views. |
| 170 | Grouping and aggregation | MISSING | `forms/` | No counts/charts/grouping by field or status. |
| 171 | Form performance analytics | PARTIAL | `FormsPage.tsx` | 3 summary `StatCard`s (Total, Published, Drafts) only; no views/drop-off/completion metrics. |
| 172 | Submission trends | MISSING | `forms/` | No time-series charts. |
| 173 | Conversion tracking | MISSING | `forms/` | Not implemented. |
| 174 | UTM tracking | MISSING | `forms/` | Not implemented. |
| 175 | Google Analytics integration | MISSING | `apps/web/` | Not implemented. |
| 176 | Google Tag Manager integration | MISSING | `apps/web/` | Not implemented. |
| 177 | Facebook Pixel integration | MISSING | `apps/web/` | Not implemented. |
| 178 | Referrer tracking | MISSING | `forms/` | Not implemented. |
| 179 | Goal tracking | MISSING | `forms/` | Not implemented. |
| 180 | Campaign tracking | MISSING | `forms/` | Not implemented. |
| 181 | CSV and PDF exports | MISSING | `forms/` | Not implemented. |
| 182 | Scheduled report delivery | MISSING | `forms/` | Not implemented. |
| 183 | Public report sharing | MISSING | `forms/` | Not implemented. |
| 184 | Private report sharing | MISSING | `forms/` | Not implemented. |
| 185 | Embedded reports | MISSING | `forms/` | Not implemented. |
| 186 | Report approval controls | MISSING | `forms/` | Not implemented. |
| 187 | Record audit and change history | IMPLEMENTED | `FormSubmissionHistory`, `AuditEvent`, `SubmissionDetailPage.tsx` | Immutable lifecycle history and audit log. |

### Category K: Mobile and field data collection (188–205)

| ID | Feature | Status | Evidence | Notes |
|---:|---|---|---|---|
| 188 | Responsive mobile form experience | IMPLEMENTED | `FormSubmitPage.tsx`, `e2e/forms.spec.ts` (`375x812`) | Responsive web layout verified at mobile viewport. |
| 189 | Android application support | MISSING | Repo-wide | Web SPA only; no Android app. |
| 190 | iOS application support | MISSING | Repo-wide | Web SPA only; no iOS app. |
| 191 | Offline form collection | MISSING | `apps/web/` | No Service Worker or IndexedDB offline queue. |
| 192 | Automatic synchronization after reconnecting | MISSING | `apps/web/` | Not implemented. |
| 193 | Photo capture | MISSING | `FormSubmitPage.tsx` | Standard `<input type="file">` only; no camera `capture` UI. |
| 194 | Image upload | PARTIAL | `FormSubmitPage.tsx`, `attachments.py` | General `file` upload supports images, no dedicated image handling. |
| 195 | QR-code scanning | MISSING | `apps/web/` | Not implemented. |
| 196 | Barcode scanning | MISSING | `apps/web/` | Not implemented. |
| 197 | Business-card scanning | MISSING | `apps/web/` | Not implemented. |
| 198 | Contact autofill | MISSING | `FormSubmitPage.tsx` | Not implemented. |
| 199 | GPS coordinate capture | MISSING | `FormSubmitPage.tsx` | Not implemented. |
| 200 | Address autofill | MISSING | `FormSubmitPage.tsx` | Not implemented. |
| 201 | Handwritten signature capture | MISSING | `forms/`, `FormSubmitPage.tsx` | Not implemented in Forms (canvas exists in `SignPortalPage.tsx` for Rooman Sign). |
| 202 | Mobile approvals | PARTIAL | `SubmissionDetailPage.tsx` | Responsive web approval UI; no native mobile app. |
| 203 | Mobile form editing | PARTIAL | `FormBuilderPage.tsx` | Responsive web builder; no touch DnD or native mobile editor. |
| 204 | Kiosk mode | MISSING | `apps/web/src/modules/forms/` | Not implemented. |
| 205 | Offline timestamps and synchronization status | MISSING | `apps/web/` | Not implemented. |

### Category L: Security, privacy and compliance (206–231)

| ID | Feature | Status | Evidence | Notes |
|---:|---|---|---|---|
| 206 | TLS protection | PARTIAL | `shared/settings.py`, `api/app.py` (HSTS in production) | Enforced in production app config; relies on external/Nginx TLS termination. |
| 207 | Encryption at rest | PARTIAL | `modules/vault/`, `models.py` (`FormSubmission.answers` JSONB) | Infra storage/Vault Transit exist, but Forms answers are stored as unencrypted JSONB. |
| 208 | Sensitive field encryption | MISSING | `models.py`, `submissions.py` | No per-field Vault encryption in `forms/`. |
| 209 | Full-form encryption | MISSING | `models.py`, `submissions.py` | Not implemented. |
| 210 | CAPTCHA protection | MISSING | `forms/`, `identity/` | Not implemented. |
| 211 | reCAPTCHA support | MISSING | `forms/` | Not implemented. |
| 212 | Cloudflare Turnstile support | MISSING | `forms/` | Not implemented. |
| 213 | Email OTP verification | MISSING | `forms/` | Forms relies on JWT login; Rooman Sign has Email OTP (`platform/sign`), not wired to Forms. |
| 214 | SMS OTP verification | MISSING | `backend/src/trust/` | Not implemented. |
| 215 | WhatsApp OTP verification | MISSING | `backend/src/trust/` | Not implemented. |
| 216 | Google account verification | MISSING | `forms/` | Platform has generic OIDC (`/oidc/exchange`), not per-form Google verification gate. |
| 217 | Double opt-in verification | MISSING | `forms/` | Not implemented. |
| 218 | DKIM support | MISSING | `platform/identity/mailer.py`, `docs/rooman-mail-setup.md` | Handled externally by Rooman IT SMTP relay; no DKIM management in app. |
| 219 | SMTP configuration | PARTIAL | `platform/identity/mailer.py` (`SmtpMailer`) | Implemented at platform level, not wired to Forms notifications. |
| 220 | Submission audit trails | IMPLEMENTED | `FormSubmissionHistory`, `AuditEvent`, `submissions.py` | Append-only DB history + platform `AuditEvent`. |
| 221 | Organization-level audit | IMPLEMENTED | `platform/audit/router.py` (`GET /api/v1/audit-events`) | Tenant-scoped RLS audit log. |
| 222 | Role-based access control | IMPLEMENTED | `platform/authorization/`, `forms/_common.py`, `test_forms_submissions.py` | `form.build`, `form.read`, `form.submit`, `form.review`. |
| 223 | User permissions | IMPLEMENTED | `platform/authorization/`, `forms/router.py` | Granular permission checks + `authz.denied` audit logging. |
| 224 | Private form access controls | IMPLEMENTED | `service.py` (`audience`), `tenant_session` + PostgreSQL RLS (`0005`) | Authenticated tenant + vendor + audience scoping. |
| 225 | Token revocation | IMPLEMENTED | `platform/identity/router.py` (`/logout`, refresh rotation) | Platform JWT refresh revocation; Forms uses platform auth. |
| 226 | Submission restrictions | PARTIAL | `service.py`, `submissions.py`, `attachments.py` | Published-only, vendor/submitter scoping, 4-eyes, max 25 attachments; no IP/rate/single-entry caps. |
| 227 | Data retention policies | PARTIAL | `modules/privacy_compliance/` (`RetentionRule`) | Platform module exists; no Forms retention adapter wired. |
| 228 | Secure deletion | PARTIAL | `modules/privacy_compliance/` (`DeletionAssessment`) | Dry-run assessment exists at platform level; no Forms purge consumer. |
| 229 | GDPR-related controls | PARTIAL | `modules/privacy_compliance/` (DSAR, RoPA, Legal Holds) | Platform DSAR/RoPA/holds exist, not wired to Forms submission data; not a formal GDPR certification. |
| 230 | HIPAA-related controls where applicable | MISSING | Repo-wide | No HIPAA BAA/PHI controls or field encryption in Forms. |
| 231 | Accessibility controls | PARTIAL | `apps/web/src/modules/forms/` | Semantic HTML/ARIA alerts and keyboard focus; not formally WCAG-certified. |

### Category M: AI capabilities (232–243)

| ID | Feature | Status | Evidence | Notes |
|---:|---|---|---|---|
| 232 | Generate forms from text prompts | MISSING | `forms/ai_adapter.py` | Not implemented. |
| 233 | Convert images into editable forms | MISSING | `forms/ai_adapter.py` | Not implemented. |
| 234 | Convert PDFs into editable forms | MISSING | `forms/ai_adapter.py` | Not implemented. |
| 235 | Extract information from uploaded documents | PARTIAL | `forms/ai_adapter.py`, `forms/doc_access.py`, `modules/trust_ai/`, `test_forms_ai.py` | Backend advisory tasks (`form_response_analysis`, `form_evidence_consistency`) run via `DeterministicRuleProvider` (dev/test) or `OllamaProvider` (configured); **no Forms frontend AI UI**. |
| 236 | Scan business cards | MISSING | `forms/` | Not implemented. |
| 237 | Automatically populate form fields from extracted information | MISSING | `forms/ai_adapter.py` (`apply_form_ai_result` raises `Forbidden`) | Explicitly advisory-only; cannot mutate submission answers. |
| 238 | Generate thank-you page content | MISSING | `forms/` | Not implemented. |
| 239 | Generate notification content | MISSING | `forms/` | Not implemented. |
| 240 | Translate forms | MISSING | `forms/` | Not implemented. |
| 241 | Generate field choices | MISSING | `forms/` | Not implemented. |
| 242 | Recommend form settings | MISSING | `forms/` | Not implemented. |
| 243 | AI assistance within form building | PARTIAL | `forms/ai_adapter.py` (`form_validation_assistance`), `test_forms_ai.py` | Backend submitter validation-assistance task exists; no builder/submitter UI in `apps/web/src/modules/forms/`. |

### Category N: Advanced features (244–262)

| ID | Feature | Status | Evidence | Notes |
|---:|---|---|---|---|
| 244 | Quiz forms | MISSING | `schema.py`, `forms/` | Not implemented. |
| 245 | Answer keys | MISSING | `schema.py` | Not implemented. |
| 246 | Scoring | MISSING | `schema.py` | Not implemented. |
| 247 | Respondent rankings | MISSING | `forms/` | Not implemented. |
| 248 | Countdown timers | MISSING | `FormSubmitPage.tsx` | Not implemented. |
| 249 | Automatic submission after timeout | MISSING | `FormSubmitPage.tsx` | Not implemented. |
| 250 | Dependent dropdowns | MISSING | `schema.py`, `FormSubmitPage.tsx` | Only `visible_when` exists; options of one `select` cannot dynamically filter by another field's value. |
| 251 | Office Use Only fields | MISSING | `schema.py` | No internal-only hidden-from-submitter field flag. |
| 252 | FAQ fields | MISSING | `schema.py` | Not implemented. |
| 253 | Image annotation | MISSING | `apps/web/src/modules/forms/` | Not implemented. |
| 254 | Customizable country lists | MISSING | `schema.py` | No built-in country list field. |
| 255 | Smart Fields | MISSING | `schema.py` | Not implemented. |
| 256 | Real-time quantity deduction | MISSING | `forms/` | Not implemented. |
| 257 | Move Back in approval workflows | MISSING | `submissions.py` | No multi-level approval stages (`returned_for_changes` only returns to submitter). |
| 258 | Shared-report record editing permissions | MISSING | `forms/` | No shared reports. |
| 259 | Google account verification | MISSING | `forms/` | Not implemented on forms. |
| 260 | Branded QR codes | MISSING | `forms/` | Not implemented. |
| 261 | Authorized CRM prefill | MISSING | `forms/` | Not implemented. |
| 262 | AI help assistant | MISSING | `apps/web/src/modules/forms/` | Not implemented in Forms UI. |

### Category O: Account and team administration (263–277)

| ID | Feature | Status | Evidence | Notes |
|---:|---|---|---|---|
| 263 | Multi-user support | IMPLEMENTED | `platform/tenancy/router.py`, `platform/identity/` | Full multi-tenant, multi-user architecture. |
| 264 | User invitations | IMPLEMENTED | `platform/tenancy/router.py` (`POST /api/v1/invitations`), `identity/router.py` (`/invitations/accept`) | Email/token invitation workflow. |
| 265 | Role and permission management | IMPLEMENTED | `platform/tenancy/router.py` (`PUT /members/{id}/roles`, `GET /roles`) | Role assignment and RBAC catalogue. |
| 266 | Form ownership transfer | MISSING | `forms/service.py` | No ownership transfer endpoint. |
| 267 | Organization-level audit | IMPLEMENTED | `platform/audit/router.py` (`GET /api/v1/audit-events`) | Tenant-scoped audit log viewer/API. |
| 268 | Account usage monitoring | PARTIAL | `modules/trust_ai/router.py` (`GET /api/v1/ai/usage`) | AI quota/usage tracking exists; no Forms submission/storage quota monitoring. |
| 269 | Portal customization | MISSING | `platform/tenancy/` | No per-tenant portal branding/logo editor. |
| 270 | Custom-domain management | MISSING | `platform/tenancy/` | Not implemented. |
| 271 | Data export administration | MISSING | `forms/`, `platform/administration/` | No tenant-wide Forms bulk data export. |
| 272 | Audit data export | MISSING | `platform/audit/router.py` | Paginated JSON API only; no CSV/signed archive export. |
| 273 | Access-token revocation | IMPLEMENTED | `platform/identity/router.py` (`/logout`, refresh revocation) | Revokes refresh sessions. |
| 274 | SMTP administration | PARTIAL | `shared/settings.py`, `platform/identity/mailer.py` | Configured via environment variables; no admin UI. |
| 275 | DKIM administration | MISSING | `platform/` | Managed externally at DNS/SMTP relay level. |
| 276 | Subscription and usage management | MISSING | `platform/` | No billing, plans, or subscription quotas. |
| 277 | Form and folder administration | PARTIAL | `FormsPage.tsx`, `forms/service.py` | List/archive forms exists; no folders or bulk admin tools. |

---

## D. Critical Gaps

1. **No Public / Anonymous Form Sharing & Embedding:** All Forms endpoints require JWT auth and `X-Frame-Options: DENY` blocks iframes; external non-logged-in users cannot fill forms, embed them on websites, or scan QR codes.
2. **No Automated Notifications or Webhooks:** `forms/events.py` only logs `form.event_processed`; submitters and reviewers receive zero email notifications, and no outbound webhooks exist.
3. **No Drag-and-Drop Builder, Multi-Page Wizard, or Field Richness:** Missing drag-and-drop reordering, multi-page breaks, formulas/calculations, subforms, signature field, phone/address/datetime, and default/prefill values.
4. **No Exports, Analytics, or Search:** Missing CSV/PDF export (individual or bulk), submission search/sort, Kanban view, and analytics/UTM tracking.
5. **Single-Step Review Only:** Missing multi-level, sequential, conditional, and delegated approvals (present in `contracts`, absent in `forms`).
6. **Zero Payments / Order Forms / Quizzes / Offline Mobile:** Entirely absent.

---

## E. Existing Implementation Reuse

Rooman Trust already has reusable platform modules that can power missing Forms capabilities **without duplicating infrastructure**:
- **Rooman Sign (`trust.platform.sign`):** Already supports `source_module` + `source_entity_id`, Email OTP, typed/drawn signature capture, consent, and PDF certificate + hash-chained audit; can power **Signature fields (#15, #201)** and **Email OTP verification (#213)**.
- **Rooman AI (`trust.modules.trust_ai` + `OllamaProvider`):** Already wired to `forms/ai_adapter.py` & `forms/doc_access.py`; can power **AI form generation (#2, #232)**, **Document extraction UI (#235)**, and **AI builder assistance (#243)** once exposed in the Forms frontend.
- **Rooman Mail (`trust.platform.identity.mailer.SmtpMailer`):** Ready for **Automated email notifications (#117–121)** via `forms/events.py` / worker.
- **Vault (`trust.modules.vault`):** Can back **Sensitive field encryption (#208)** for PII answers.
- **Privacy & Compliance (`trust.modules.privacy_compliance`):** Can back **Retention & secure deletion (#100, #227–229)** by adding a Forms retention/deletion adapter.
- **Audit (`trust.platform.audit`) & Outbox/RabbitMQ (`trust.shared.outbox`, `worker`):** Already active; can power **Webhook delivery (#126, #152)** and **Audit export (#272)**.
- **Contracts (`trust.modules.contracts`):** Provides proven patterns for **Multi-level/delegated approvals (#102–108)**, **CSV/PDF export (#94–96)**, and **Expiring/password-protected external share links (#63–64)**.
- **Tenancy & Identity (`trust.platform.tenancy`, `identity`):** Already provides multi-user, invitations, RBAC, and token revocation (**#263–265, #273**).

---

## F. Recommended Implementation Roadmap

### P0 — Essential for a Usable Enterprise Forms Product
1. **Drag-and-Drop & Field Reordering + `help_text` Builder UI (#1, #24)** — pure frontend + schema order preservation.
2. **Email Notifications (#117–119, #132)** — wire `forms/events.py` / worker to `ctx.mailer` (`SmtpMailer`, requires Rooman SMTP config in prod).
3. **Submission Search, Sorting, CSV & Individual PDF Export (#83, #86, #94, #96)** — backend query + `pypdf` certificate/summary export.
4. **External / Public Tokenized Form Links & QR Codes (#63, #70, #80)** — reuse `contract_share_link` / `sign_signer` `{tenant_id}.{token}` pattern for RLS-safe unauthenticated submissions.
5. **Missing Core Fields (`phone`, `address`, `time`/`datetime`, `radio`, `signature` via Rooman Sign) (#6, #7, #8, #10, #15)**.

### P1 — Important Advanced Business Capabilities
1. **Multi-Page Forms, Page Navigation & Skip Logic (#22, #29, #33–35)**.
2. **Multi-Level, Sequential & Delegated Approvals (#102–108, #257)** — mirror `contracts` approval stages.
3. **Outbound Webhooks & Custom Integration Routing (#126, #152, #156)** — worker-dispatched signed HTTP webhooks from `OutboxEvent`.
4. **Forms Retention & Secure Deletion Adapter (#100, #227–228)** + **Vault Sensitive Field Encryption (#208)**.
5. **Form Analytics, Trends, Kanban & Grouping (#87, #165, #170–172)** + **Prefill & Office-Use-Only Fields (#25, #40, #251)**.

### P2 — Advanced, AI & Ecosystem Capabilities
1. **AI Form Generation & Document Extraction UI (#2, #232–235, #241–243)** — requires live `OllamaProvider` (or optional cloud LLM) for real inference.
2. **Themes, Custom CSS, Custom Domains, i18n/RTL & PDF Layout Editor (#44–48, #50, #56–62)** — requires DNS/TLS infra for custom domains.
3. **Payment & Order Forms (#133–148)** — requires external payment gateway credentials/contracts (e.g., Razorpay/Stripe).
4. **Third-Party Connectors (Google Sheets/Drive, M365/Teams, Zapier) (#158–163)** — requires OAuth app credentials.
5. **Quizzes, Timers, Native Mobile Apps & Offline Sync (#189–192, #244–249)** + **CAPTCHA/Turnstile (#210–212)** — requires external keys for Turnstile/reCAPTCHA.

---

## G. Test Evidence (Executed During This Audit)

All existing Forms unit and integration tests were executed safely without modifying any code:
- **Backend Forms Unit Tests** (`pytest tests/unit/test_form_schema.py tests/unit/test_forms_ai.py tests/unit/test_forms_events.py -q`): **`28 passed`** (`7.27s`, exit code `0`).
- **Backend Forms Integration Tests** (`pytest tests/integration/test_forms_ai.py tests/integration/test_forms_api.py tests/integration/test_forms_attachments.py tests/integration/test_forms_builder.py tests/integration/test_forms_events.py tests/integration/test_forms_submissions.py -q`): **`24 passed`** (`35.54s`, exit code `0`).
- **Frontend Forms Unit Tests** (`npx vitest run src/modules/forms/pages.test.tsx --maxWorkers=1`): **`8 passed`** (`14.81s`, exit code `0`).
- **Playwright E2E (`apps/web/e2e/forms.spec.ts`):** Verified passing in the immediately preceding regression run (`1 passed` as part of `10 passed, 1 skipped`).

---

## H. Final Assessment

1. **How complete is Rooman Trust Forms compared with Zoho Forms?**  
   **`15.52%` implemented** (`43 / 277`), plus `12.27%` (`34`) partial and `72.20%` (`200`) missing.
2. **Which major Zoho Forms capabilities are already present?**  
   Multi-tenant RLS-isolated form builder with immutable versioning & template cloning, 9 core field types with ReDoS-safe validation, bounded `all`/`any` conditional visibility/requiredness, quarantined & malware-scanned file attachments, draft/save/resume, centralized submission inbox with 4-eyes single-step review/return/reject, immutable submission & audit history, REST API (21 endpoints), and backend advisory AI integration.
3. **Which major capabilities are missing?**  
   Public/unauthenticated sharing, website/iframe embedding, QR codes, drag-and-drop builder, multi-page forms, formulas/subforms/signatures, automated email notifications, outbound webhooks, CSV/PDF exports, search/sort/Kanban/analytics, multi-level approvals, payments/orders, third-party SaaS integrations, quizzes/timers, and native mobile/offline apps.
4. **Which capabilities are only UI placeholders?**  
   None in `apps/web/src/modules/forms/` (the Forms UI is strictly wired to working APIs). On the backend, `form_ai_suggestion` table (`0005`) is unused (AI results live in `trust_ai`), and `forms/events.py` (`form.event_processed`) is an audit-only hook without actual email/webhook delivery.
5. **Which features are implemented but not tested?**  
   All 43 implemented features have direct unit, integration, or E2E test coverage; the only gap in Forms UI test coverage is that `ai_adapter.py` / `doc_access.py` are tested in backend unit/integration tests (`test_forms_ai.py`), while the Forms frontend has no AI UI yet.
6. **What should be implemented next?**  
   Start with **P0**: drag-and-drop field ordering, email notifications via `SmtpMailer`, submission search/sort + CSV/PDF export, tokenized external/public form links + QR codes, and wiring **Rooman Sign** as a Forms `signature` field alongside `phone`/`address`/`datetime`/`radio`.

---

## I. Implementation Progress Addendum (Slices 1 & 2 — 2026-12-07)

### Slice 1 Implemented Feature IDs
- **Builder & Fields:** `#1` (drag-and-drop + Up/Down reordering), `#6` (`phone`), `#8` (`time`/`datetime` added alongside `date`), `#10` (`radio`), `#15` (`signature` field in schema/public runner), `#19` (bounded arithmetic `formula`), `#20` (`heading`), `#21` (`divider`), `#22` (`page_break`), `#24` (`placeholder`, `alias`), `#25` (`default_value`), `#28` (`custom_error`), `#29` (multi-page runner), `#53` (custom error strings).
- **Public Sharing, Embed, Exports, Mail, Webhooks & Approvals:** `#63` (`/api/v1/public/forms/{token}` + `/f/:token`), `#66–#69` (`embed_enabled` + iframe/button snippets), `#70` (`qr_svg`), `#74` (`availability_start`, `availability_end`, `max_submissions`), `#80` (`thank_you_message`, `redirect_url`), `#83` (`q` search), `#86` (`sort_by`, `sort_dir`), `#90` (`/assign`), `#94` (`/export.csv`), `#96` (`/export.pdf`), `#102, #104, #107, #108, #110` (multi-level sequential `approval_stages`, delegation, threaded comments), `#112, #117, #118, #119, #132` (Rooman Mail notifications + `FormNotificationLog`), `#126, #152` (HMAC-SHA256 signed webhooks with SSRF protection, delivery history & retries).
- **Verified by:** `test_forms_enterprise.py` (`1 passed`), `test_forms_api.py`, `test_forms_builder.py`, `test_forms_submissions.py`, `test_forms_attachments.py`, `test_forms_events.py`, `test_forms_ai.py`.

### Slice 2 Implemented Feature IDs
- **Kanban, Analytics & Reports:** `#87, #168` (`SubmissionsPage` Kanban drag-and-drop + `/api/v1/form-submissions/{id}/kanban`), `#165, #166, #167, #171, #172, #173, #174` (`FormAnalyticsPage`, `/api/v1/forms-analytics`, `FormViewEvent` conversion/trends/UTM), `#97, #131, #181, #182` (`FormReport` + `/api/v1/form-reports` + CSV/email delivery).
- **Privacy Retention & Vault Encryption:** `#100, #227, #228` (`/api/v1/forms/retention/assess-purge` integrated with `LegalHold` dry-run & auditable purge), `#207, #208` (`forms/crypto.py` AES-256-GCM + AAD Vault-backed encryption for `sensitive: true` fields).
- **AI Form Generation & Document Extraction:** `#2, #232, #234, #235, #243` (`/api/v1/forms/ai/generate` via `OllamaProvider` / deterministic fallback, `/api/v1/forms/ai/extract-document` PDF/text extraction, draft-only human review UI in `FormsPage.tsx`).
- **Verified by:** `test_forms_slice2.py` (`1 passed`), `test_migrations.py` & `test_tenant_isolation.py` (migration `0012` + RLS), `tests/unit` & `tests/security` (`167 passed`), `vitest` (`57 passed`), `vite build`, and Playwright `e2e/forms.spec.ts` (`1 passed`).

### Remaining Feature Scope (Slices 3+)
- **Payments & Order Management:** `#133–#148`, `#256` (requires payment gateway credentials/contracts).
- **External SaaS Connectors & Prefill:** `#40–#41`, `#153–#164`, `#261` (requires OAuth credentials for Google/Microsoft/CRM).
- **Quizzes, Timers, Multilingual/RTL, Mobile/Offline & Portal/Domain Admin:** `#44–#51`, `#56–#60`, `#77–#78`, `#189–#205`, `#210–#218`, `#244–#255`, `#266–#276`.
