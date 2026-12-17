# AI-Native Gap Analysis and Roadmap

Date: 2026-12-17. Inputs: the five product specs (Master Blueprint, CLM Blueprint, Privacy+GRC Spec, Vault Spec) and a read-only review of this repo at `main` (migration head 0035).

Scope note: this is a code-structure review (modules, models, task registry, routing, ports). I did not run the app or exercise behaviour beyond what the existing tests already cover. "Missing" means I found no corresponding code or table; verify before committing to estimates.

## 1. What the specs ask for, reduced to AI-native essentials

All specs converge on one idea: AI is a governed execution layer, not a chatbot. Seven requirements recur:

1. **Orchestrator + specialist agents** with registries, scopes, budgets, kill switch.
2. **Plan → approve → execute → verify** with autonomy tiers (observe / recommend / prepare / bounded execute / high-impact human approval / irreversible with legal approval).
3. **Typed tools** called under the invoking user's delegated identity, policy-checked before every call and again before irreversible actions.
4. **Permission-aware retrieval** (tenant, record, field, document), source-cited answers, abstention on low confidence.
5. **Transparency contract** on every output: understood / sources checked / verified vs inferred / recommendation / needs human decision / what happened.
6. **Evidence graph**: vendor, contract, DPA, processing activity, data asset, control, risk, evidence, identity, secret linked by stable IDs.
7. **Evaluation and adversarial testing**: gold sets, citation correctness, prompt-injection tests, cross-tenant retrieval attempts, human-override metrics.

## 2. What already exists (strong base)

The `trust_ai` module is more mature than a typical starting point. Found in code:

| Capability | Where | Status |
|---|---|---|
| Async AI job model, idempotency, request fingerprint, lease renewal, cancel | `trust_ai/gateway.py`, `models.py` | Built |
| Five-factor routing (platform / tenant / data class / task / ZDR) with private-first default | `trust_ai/routing.py` | Built |
| Provider abstraction: deterministic, Ollama, private runtime, approved cloud | `trust_ai/providers.py` | Built |
| Redaction before cloud calls (defence in depth) | `routing.py` | Built, pattern-based only |
| Quota reservation + usage ledger | `gateway.py`, `AiQuotaCounter`, `AiUsageLedger` | Built |
| Versioned prompt templates with body hash, draft/publish | `trust_ai/prompts.py` | Built |
| Strict Pydantic output schemas per task; document-citation requirement flag | `trust_ai/tasks.py` | Built |
| Human review queue and review decision on results | `gateway.py`, `AiReview`, FE `AiReviewQueuePage` | Built |
| Apply-result port (AI result writes back to a module after review) | `shared/ai_ports.py`, `api/ai_wiring.py` | **Only 2 of 19 tasks** (`vendor_document_extraction`, `contract_clause_identification`) |
| ACL-enforced document chunk retrieval | `documents/service.py` (`DocumentsRetrievalAdapter`) | Built, **full-text search only** |
| 19 registered tasks across vendors, contracts, forms, evidence | `tasks.py` | Built |
| AI form generation from prompt / PDF with deterministic fallback | `forms/ai_gen.py` | Built |
| Transactional outbox + RabbitMQ consumers, idempotent | `shared/outbox.py`, `workers/runner.py` | Built |
| Audit trail, SIEM export, UEBA anomaly baselines | `platform/audit`, `security_audit` | Built (UEBA is statistical, not LLM) |
| Vault: items, grants with TTL, approve/deny/revoke, rotation, access log, MFA/step-up | `modules/vault` | Built (business vault + JIT-style grants) |
| Privacy: processing records, DSAR, retention rules, legal holds, deletion assessments | `modules/privacy_compliance` | Built |
| Compliance controls, evidence items, compliance reports | same | Built (thin) |

Takeaway: the **gateway is the right foundation**. The spec's "model gateway + governed jobs + review" is largely there. What is missing is everything above it (orchestration, tools, plans, agents) and below it (semantic retrieval, graph).

## 3. Gaps against the specs

### 3.1 AI platform layer (highest leverage)

| Spec requirement | Gap |
|---|---|
| Orchestrator / AI workspace (conversational, intent → agent) | None. Only per-task `POST /ai/jobs`. |
| Agent registry (owner, tools, scopes, model, eval score, lifecycle) | None. Tasks are registered, agents are not. |
| Typed tool registry with policy gate before every call | None. Gateway reads subjects via ports; it cannot call services. |
| Action plans with tiers, approval, execute, verify | None. Review exists, but "apply" is a per-task adapter, not a general plan/step model. |
| Autonomy tiers configurable per tenant/action | None. `requires_human_review` is a task boolean. |
| Agent identities with short-lived scoped credentials | None (needs Vault integration). |
| Semantic retrieval + hybrid ranking | No pgvector/embedding references found. FTS only. |
| Business context graph | No typed entity-link table. Relationships are ad-hoc FKs per module. |
| Prompt-injection defences and tests | Not found. Redaction exists; instruction/data separation and injection tests do not. |
| Evaluation service (gold sets, precision/recall by field) | Not found. |
| Transparency envelope (7-part) as a shared output contract | Findings schemas are per-task; no common envelope. |
| User-visible AI activity ledger | Audit events exist; no AI-specific ledger view. |

### 3.2 Domain coverage

| Domain | Exists | Missing vs spec |
|---|---|---|
| **Contracts / CLM** | Enterprise features, negotiation, collab, signing, AI summarise/clause tasks | Obligation monitoring agent, renewal agent, playbook deviation review, portfolio Q&A, only 2 apply-enabled AI tasks |
| **Forms** | Builder, portal, analytics, AI form gen | Process Architect (form + workflow + data map + tests), simulation/test mode, triage agent |
| **Workflow** | Task model, state-machine transitions | Versioned definitions, designer, simulation, SLA timers/escalation, parallel/quorum approvals |
| **Privacy** | Processing records (RoPA), DSAR, retention, holds, deletion assessments | Data inventory/discovery connectors, data flows/transfers, notices + consent, DPIA/PIA/TIA, privacy incidents, jurisdiction-versioned obligation catalog (DPDP) |
| **GRC** | Controls, evidence items, compliance reports | Framework catalogue + versions, control↔requirement mapping, risk register, policies + attestations, control tests/continuous monitoring, issues/remediation, audit management, regulatory change |
| **Vendors / TPRM** | Onboarding, risk scoring, document tasks | Questionnaires, subprocessor tracking, continuous reassessment, offboarding orchestration |
| **Vault** | Items, grants, rotation, MFA, audit | Machine identities/secrets API, agent identities, access reviews, exposure detection, PAM sessions (defer) |

## 4. Where to make it AI-native: design

Principle: keep deterministic code as the system of record and policy engine; use AI to propose, explain, draft, classify, and coordinate. Never let a model decide authorization, approval, deletion, risk acceptance or legal applicability.

### Layer A: Action Plan Engine (new, builds on gateway)
- Tables: `ai_plan`, `ai_plan_step`, `ai_plan_approval`. A plan is a list of typed steps, each naming a tool, arguments, tier, expected effect, rollback.
- State machine: `proposed → approved → executing → verified | failed | partial`.
- Server re-checks approval and permission **at execution time**, not at UI time.
- Generalises today's review + `apply` port so all 19 tasks can propose changes uniformly.

### Layer B: Tool registry with policy gate
- Each tool wraps an existing service function (e.g. `contracts.create_obligation`, `vault.request_access`, `privacy.create_dsar_task`) with Pydantic in/out schemas, required permission, tier, idempotency key.
- Tools execute as the **delegating user's Principal** (the codebase already rehydrates actors in `_rehydrate_actor`). Agents never get more than the user.
- Tier 4–5 tools (approve, delete, disclose, reveal secret) are not exposed to agents at all; agents can only prepare the request.

### Layer C: Agent registry + orchestrator
- `ai_agent` table: key, version, allowed tasks/tools, data-classification ceiling, budget, status, owner, eval score.
- Orchestrator endpoint: intent → agent → plan, returning the transparency envelope.
- Start with 4–5 agents, not 30: **Vendor Intake, Contract Review, Privacy (RoPA/DSAR), Evidence/Control Mapping, Access Analyst**.

### Layer D: Transparency envelope (shared output contract)
Every AI result carries: `understood`, `sources[]` (record id + version + timestamp), `verified[]`, `inferred[]` (with confidence/uncertainty), `recommendation`, `needs_human[]`, `outcome` (post-execution). Fields without a source are marked inferred by schema, not by convention. The review UI renders this uniformly.

### Layer E: Retrieval and graph
- Add pgvector hybrid (FTS + vector) behind the **existing** `DocumentRetrievalPort`, keeping ACL filtering in SQL.
- Add an `entity_link` table (tenant, from_type/id, to_type/id, relation, source, confidence, verified_by) as the Trust Graph projection. FK relations stay the source of truth; links add cross-module edges (vendor↔processing record↔contract↔control).
- Candidate/AI-proposed links stay `unverified` until an owner confirms (matches the spec's "AI suggestions remain unconfirmed").

### Layer F: Safety and evaluation
- Injection harness: malicious text in contracts, vendor forms, evidence files must not change tool permissions or plan content beyond data.
- Cross-tenant retrieval and prompt-leak negative tests (the repo already has strong tenant isolation tests to extend).
- Gold sets per task with precision/recall by field type; track human override rate from `AiReview`.
- Make secrets structurally unreachable: AI context builders must refuse vault payload types.

## 5. Recommended slice order

Spec consensus: prove one vertical workflow. Proposed slices, each shippable:

| # | Slice | Contents | Why first |
|---|---|---|---|
| 1 | **AI platform core** | Plan engine, tool registry, transparency envelope, activity ledger UI, injection + isolation tests | Everything else depends on it; reuses gateway |
| 2 | **Vendor onboarding agent (flagship)** | Form intake → extraction (exists) → risk (exists) → proposed privacy record + contract request + access request, all as plans needing approval | Exercises vendors, forms, contracts, privacy, vault with existing code |
| 3 | **Evidence and control mapping** | Framework catalogue + versions, control↔requirement mapping, evidence freshness, AI-suggested mappings (unverified until approved) | GRC is the thinnest domain; unlocks audit workflows |
| 4 | **Privacy depth** | Notices/consent, DPIA assessment agent, incidents, DSAR search-plan agent with deletion safeguards | Builds on RoPA/DSAR |
| 5 | **Risk register + issues/remediation + exceptions** | Explainable scoring (inputs visible), remediation agent that cannot close without evidence | Completes GRC core |
| 6 | **Agent identities and secrets** | Machine/agent identity, short-lived scoped tokens via Vault, access-review agent | Needs slice 1 tool gate |
| 7 | **Semantic retrieval + graph + evals** | pgvector, entity_link, eval dashboards | Quality multiplier, not a prerequisite |
| Defer | PAM session proxy/recording, broad data-discovery connectors, regulatory change monitoring | Specs themselves say partner or separate programme |

## 6. Decisions needed from you before building

1. **Model/provider policy**: confirm private-first (Ollama/private runtime) stays default, and whether any cloud provider is approved for tenant opt-in.
2. **First customer segment and jurisdiction**: India-first (DPDP, versioned commencement dates) or multi-jurisdiction.
3. **Slice 1 scope**: platform core only, or core plus the vendor-onboarding flagship in one go.
4. **Vault**: stay with business vault + grants for now, or add machine/agent identities in the first quarter.
5. **Legal content**: who supplies/validates DPDP and framework text (licensing, counsel review).

## 7. Risks and cautions

- Pattern-based redaction is explicitly not a guarantee; keep restricted data private-only.
- The spec's own caveat applies here: do not market "AI compliance"; frame as faster evidence and controlled execution with named human approvers.
- Tier 4/5 actions must stay human-only even if a tenant asks for more autonomy.
- Vendor feature claims in the specs are desk research; treat competitive parity statements as unverified.
- Known pre-existing debt: `main` currently fails mypy (39 errors in billing/SAML/UEBA/region/compliance-reports) and ruff (17 errors). Fix before re-enabling CI.

---

## Slice 1 status: AI platform core (implemented on `feat/ai-platform-core`, uncommitted)

**What exists now**

| Piece | Where |
|---|---|
| Typed tool registry (tier 2-3 only; human-only permissions and tier 4/5 refused at registration) | `backend/src/trust/modules/trust_ai/tools.py` |
| Concrete tools wired in the composition layer (first tool: `workflow.create_task` with a read-back verifier) | `backend/src/trust/api/ai_tools.py` |
| Plan engine: propose, approve, reject, cancel, execute, verify | `backend/src/trust/modules/trust_ai/plan_service.py` |
| Seven-part transparency envelope (verified claims must cite a listed source) | `plan_models.py` |
| Tables `ai_plan`, `ai_plan_step`, append-only `ai_plan_event` (forced RLS) and permissions `ai.plan.create/read/decide` | migration `0036` |
| API `/api/v1/ai/plans`, `/ledger`, `/tools` | `plan_router.py` |
| UI: Action Plans page with envelope, steps, ledger, approve/reject/execute | `apps/web/src/modules/trust_ai/AiPlansPage.tsx` |

**Guarantees enforced and tested**

- A proposal never executes anything; only a human holding `ai.plan.decide` can approve, reject or execute (`ai.plan.decide` is in `HUMAN_ONLY`, so an AI principal is refused).
- Steps run as the approving human, so each tool re-checks that person's own permissions: a plan cannot escalate access.
- Unknown tools and tier 4/5 actions cannot appear in a plan.
- A failed step skips the rest and the plan ends `partial`; retrying skips steps already done, so side effects are not repeated.
- A step that succeeds but fails its verifier is reported as unverified, never as success.
- Ledger rows cannot be updated or deleted by the runtime database role; all data is tenant-isolated.

**Known limits (deliberate for slice 1)**

- Every plan needs human approval; there is no auto-approve autonomy policy yet.
- If the server dies mid-execution a plan stays `executing`; there is no recovery sweeper yet.
- Only one tool is registered. More tools arrive with slices 2-5.
- No model produces plans yet. Plans come from callers (human or agent identity); the vendor-onboarding agent in slice 2 is the first producer.

---

## Slice 2 status: vendor onboarding agent (implemented on `feat/vendor-onboarding-agent`, uncommitted)

Built on slice 1 (this branch is stacked on `feat/ai-platform-core`, PR #17).

**What exists now**

- `POST /api/v1/ai/agents/vendor-onboarding/propose {vendor_id}` runs the agent (`backend/src/trust/api/ai_agents.py`).
- The agent reads the vendor and its gaps through the vendor service, so vendor permissions and tenant scope still apply. It is deterministic: no model is involved yet.
- It writes a transparency envelope. Verified claims cite the vendor record or the gap report; AI findings that nobody confirmed appear only as inferred.
- It proposes a plan (marked AI-proposed, `agent_key = vendor_onboarding_v1`) with up to three steps:
  1. `vendor.assess_risk` (tier 2, new tool): records the advisory assessment.
  2. `workflow.create_task`: chase missing or expired documents.
  3. `workflow.create_task`: review task, only when the vendor has submitted.
- A second request while a plan is open returns that plan instead of creating a duplicate.
- UI: "Propose onboarding follow-ups (AI)" on the vendor page, linking to Action Plans.

**What the agent deliberately cannot do**

- It cannot verify documents, approve or reject a vendor, set the risk tier, invite the vendor or send email. Those need human judgement or reach outside the tenant, and no such tool is registered.
- The plan runs only after a human approves it, and it runs as that human.

**Not done yet (from the roadmap line for slice 2)**

- Proposed privacy record, contract request and vault access request. They need tools in privacy, contracts and vault, which have stricter permissions and need their own design.
- A model-written envelope. The facts here come from code, which is deliberate for a first, testable version.

---

## Slice 3 status: evidence and control mapping (implemented on `feat/evidence-control-mapping`, uncommitted)

Stacked on slice 2 (PR #18) and slice 1 (PR #17).

**What exists now**

- Framework catalogue with versions: `grc_framework` and `grc_requirement` (migration `0037`, forced RLS). SOC 2 (2017) and ISO/IEC 27001 (2013) can be activated per tenant from built-in lists; custom frameworks can be created. The same key can have several versions; a framework can be retired.
- Control-to-requirement mapping: `grc_control_mapping`, one row per (control, requirement), with status `suggested`, `approved` or `rejected`, its origin (`human` or `ai`), method, confidence and rationale. The database enforces that a decision names a decider.
- AI-suggested mappings: `suggest_mappings` proposes mappings and tags them `ai`. The current method is a deterministic lexical-overlap score (`lexical-overlap-v1`, recorded on every row), not a model. Rejected pairs are never re-suggested.
- Human decision: new human-only permission `grc.mapping.decide` (held by the compliance officer, not by tenant admin, matching the existing privacy write rules). Approving or rejecting needs it; rejecting needs a reason. A person with that permission can also map a control directly, which is approved on the spot and recorded as human.
- Evidence freshness and coverage: per framework (default 365 days, configurable). A requirement is `covered` only if an approved mapping points to a control with verified evidence that is neither past `valid_until` nor older than the framework's maximum age. Other states: `stale`, `no_evidence`, `unmapped`. Suggestions never count.
- Plan tool `grc.suggest_mappings` (tier 2) so the plan engine from slice 1 can run it; verified by reading the rows back.
- API under `/api/v1/privacy/frameworks` and `/mappings`; UI page "Frameworks" under Privacy & Compliance.

**Limits**

- Requirement text is title and category only; official criteria wording is not bundled, so keyword matching is weak. Content ownership of framework text is still an open decision.
- The existing compliance reports still use their own hard-coded control lists; they are not yet driven by this catalogue.
- Stale-evidence reminders (tasks or notifications) are not built; coverage shows the state but nothing chases it.
- Model-based mapping suggestions are not built.

---

## Slice 4 status: privacy depth (implemented on `feat/privacy-depth`)

Stacked on slices 1-3 (PRs #17, #18, #19).

**What exists now**

- **Privacy incident register** (`privacy_incident`, migration `0038`, forced RLS). Each incident has a severity, a detection time and a notification deadline (72 hours by default, configurable per incident). The view shows hours remaining, an overdue flag and a late-notification flag. Flow: reported, assessing, then a decision (`notification_required` or `no_notification_required`), then notified (with reference and time), then closed. Out-of-order steps are refused. The database also enforces that a decision names a decider and that "notified" has a time and a reference.
- **DPIA records** (`privacy_dpia`): one open DPIA per processing record (unique index). Draft, submitted, approved or rejected. Submitting needs at least one risk, a residual risk and a conclusion. Approving or rejecting needs `privacy.decision.sign`.
- **Deterministic DPIA screener** (`dpia-screen-v1`): flags active processing records with sensitive categories, vulnerable subjects, restricted classification, cross-border transfer, or consent with no recorded mechanism. It is a prompt for review, not a legal determination.
- **DPIA agent**: `POST /api/v1/ai/agents/dpia-screening/propose` proposes a plan of empty AI-origin drafts (tool `privacy.draft_dpia`, tier 2). Humans complete, submit and approve them.
- **DSAR search-plan agent**: `POST /api/v1/ai/agents/dsar-search/propose`. It reads the request, the active processing inventory and legal holds, and proposes search tasks that inherit the request deadline. Safeguards: no search tasks before identity is verified; erasure requests get a "check legal holds and retention before any deletion" task; the plan contains only `workflow.create_task` steps, so it cannot delete anything; the envelope says deletion must go through a deletion assessment.
- **Permissions**: `privacy.incident.manage`, `privacy.dpia.manage` and `privacy.decision.sign` (human only). The compliance officer holds them; tenant admin does not, matching the other privacy write permissions.
- **UI**: "Incidents & DPIAs" page under Privacy & Compliance, and a "Propose search plan (AI)" button on the DSAR detail page.

**Not done**

- **Notices and consent**: not built. They need their own data model and legal text.
- **Obligation rules**: the 72-hour window is a default, not a jurisdiction-aware rule. A jurisdiction-versioned obligation catalogue (for example India DPDP) is still open.
- **DSAR matching**: it lists every active processing record, because records carry no link to specific subjects. It does not search real data.
- **Notifications**: nothing alerts anyone as an incident deadline approaches.
