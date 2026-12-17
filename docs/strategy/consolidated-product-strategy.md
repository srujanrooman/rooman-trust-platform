# Rooman Trust: Consolidated Product Strategy

Date: 2026-12-17. Status: draft for decision. No code changes accompany this document.

**Sources.** The five research specifications (Master Platform Blueprint, CLM Blueprint, Privacy and GRC specification, Vault specification), the AI-native gap audit (`docs/audits/ai-native-gap-analysis-and-roadmap.md`), the external assessment you shared, and the repository as it stands (slices 1-4 of the AI work are on unmerged branches, see section 9).

**How to read the labels.** *Built* means working code with tests in this repository. *Thin* means it exists but is shallow. *Missing* means not in the repository. *Opportunity* means a possibility that nobody has verified: no Rooman product other than Trust was inspected for this document, and no customer demand has been tested.

---

## 1. Position and principles

**Position.** Rooman Trust is a business trust and governance platform. A business process can move across contracts, information collection, privacy, risk, compliance, credentials and AI governance without re-collecting information, losing accountability, or bypassing access controls.

The differentiator is the connected workflow, not the module count. Mature specialists already exist in CLM, PAM and GRC; Rooman should not claim feature superiority over them.

**Principles.**
1. One platform, independent modules, shared services. Modules never import each other; they cooperate through ports, events and a shared link layer (section 5).
2. AI prepares and recommends; people decide anything consequential. AI runs as the approving person, never with wider access than that person has.
3. Every AI claim names its source; anything unsourced is labelled as an inference.
4. Privacy and GRC keep separate domain models and share evidence, vendors, workflows and audit.
5. Guided workflows and sensible defaults first (SME); configuration depth later (enterprise).
6. Security-sensitive capabilities (secrets, privileged access) are staged and independently reviewed before they hold production secrets.

---

## 2. What exists today

| Area | State | What is there |
|---|---|---|
| Platform core | Built | Multi-tenant isolation with forced row-level security, roles and permissions, audit log, transactional outbox with workers, SAML, behaviour-anomaly baselines, regions, billing, notifications |
| Vendors | Built | Onboarding workflow and checklist, document upload with AI extraction, rule-based advisory risk, duplicates, CSV import and export, due-diligence assessments, remediations, incidents, offboarding endpoints (depth not reviewed) |
| Contracts | Built | Lifecycle, approvals, negotiation, collaboration, signing, AI summary and clause tasks. Only two AI tasks can write back to records |
| Forms | Built | Builder, portal, analytics, AI form generation |
| Documents | Built (thin retrieval) | Library with access checks; retrieval is full-text only, no semantic search |
| Vault | Built (business vault) | Items, grants, time-boxed reveal (human only), access log, rotation, password policy. Not a secrets manager and not PAM |
| Workflow | Thin | Standalone tasks and state transitions. No designer, versioned definitions, SLA timers or parallel approvals |
| Privacy | Built | Processing records, DSAR, retention, legal holds, deletion assessments |
| GRC | Thin (before slice 3) | Controls, evidence, compliance reports with hard-coded lists |
| Trust AI | Built | Job gateway with quotas, private-first routing, prompt versions, 19 tasks, human review queue |

**Added by the AI slices (unmerged branches):**
- Slice 1: typed tool registry, approval-gated action plans, append-only AI activity ledger.
- Slice 2: vendor onboarding agent (advisory risk assessment, follow-up tasks).
- Slice 3: framework catalogue (SOC 2, ISO 27001, custom), control-to-requirement mappings that stay unverified until a human approves, evidence freshness coverage.
- Slice 4: privacy incident register with a notification clock, DPIAs with a rule-based screener, DPIA drafting agent, DSAR search-plan agent that never proposes deletion.

All current agents are deterministic code. No language model produces plans yet.

---

## 3. What the research adds

Summarised at product level (detail is in the specifications):
- **CLM:** contract intake and templates, drafting assistance, playbook deviation review, obligation monitoring, renewals, amendments, portfolio questions.
- **Vault:** credential lifecycle, secrets for developers and applications, machine and vendor identities, access reviews, then privileged access (discovery, just-in-time access, brokering, session control), and governed access for AI agents.
- **Privacy:** data inventory and discovery, data flows and transfers, notices and consent, privacy impact assessments, incidents, jurisdiction-versioned obligations (for example India DPDP).
- **GRC:** risk register, policies and attestations, control testing and continuous monitoring, issues and remediation, audit management, regulatory change.
- **AI and platform:** orchestrator, agent registry, semantic retrieval, an evidence graph linking vendors, contracts, data, controls and identities, evaluation and prompt-injection testing.

---

## 4. Gaps against the research

| Domain | Main gaps | Size |
|---|---|---|
| Cross-module links | Vault, privacy records, DPIAs and GRC controls have no link to vendors; contracts and forms link to vendors only through their own ids | Large, blocks the flagship |
| Contracts (CLM) | Obligation monitoring, renewals, playbook review, portfolio Q&A, intake and templates | Large |
| Vendors | Privacy review and contract request steps; vendor-linked access with expiry | Medium |
| Vault | Access reviews, recovery, independent cryptographic review, secrets manager, machine identities, PAM | Large, security-critical |
| Privacy | Notices and consent, data discovery connectors, transfer register, jurisdiction rules, deadline alerts | Large |
| GRC | Risk register, policies and attestations, control tests, issues and remediation, audit management | Large |
| Workflow | Designer, versioned definitions, SLA and escalation | Medium |
| AI | Model-written plans, semantic retrieval, agent identities, evaluation harness, injection tests | Large |
| Product | SME and enterprise packaging, onboarding guidance, first-release scope | Medium |

---

## 5. Shared platform services

| Service | Today | Needed for the connected workflow |
|---|---|---|
| Identity and permissions | Built, including human-only permissions | Agent identities with narrower scopes, vendor-scoped access |
| Vendor and party record | Vendors module owns it | Other modules must reference it without importing it |
| **Entity link layer** | Missing | A typed registry of links (for example vendor to contract, vendor to processing record, control to evidence). It must live in shared code and be tenant-isolated, because modules are forbidden to import each other |
| Workflow and tasks | Thin | Task links to any entity, due dates, simple SLA reminders |
| Audit and activity ledger | Built (audit) and built (AI ledger) | One correlation id carried across a whole business process |
| Evidence | Built in privacy module | Reference evidence from any module with freshness rules (done for GRC) |
| AI gateway and plan engine | Built | Models behind it, retrieval, evaluation |
| Events and notifications | Built (outbox, notifications) | Deadline and expiry alerts as a standard feature |

**Key design decision:** build the entity link layer first. It is what makes "one process across modules" possible without breaking module independence, and every later capability uses it.

---

## 6. Rooman product integration opportunities

These are **opportunities only**. They need verification of each product's APIs, identity model and data before anyone describes them as live or planned.

| Rooman product | Possible use | Prerequisite to check |
|---|---|---|
| CRM | Customer contracts, protected customer credentials, privacy workflows | Shared identity, customer record mapping |
| ERP | Supplier risk, supplier agreements, controlled system access | Supplier master data source of truth |
| HRMS | Employee access lifecycle, secure employee records | Joiner, mover, leaver events |
| Hire AI | Candidate data governance, employment agreements | Retention rules for candidate data |
| Books / Billings | Financial document intelligence, controlled access | Document and permission model |
| Cybersecurity Agent | Credential exposure and access-risk evidence | Event feed and evidence format |
| SME BOS / Bwise | Shared view of risk, contracts, privacy and access | Common reporting model |
| Project Management | Project agreements, approvals, vendor access | Project to vendor links |
| LMS / Education Oasis | Learner data governance, certificates, privacy workflows | Data classification of learner records |

Common prerequisites for all of them: stable public APIs, an event contract, shared identifiers, and cross-product authorization.

---

## 7. Priorities, dependencies and release plan

**Sequence** (each step depends on the one before):

1. **Connect what exists.** Entity link layer, vendor links from privacy records, contracts, evidence and Vault, one correlation id, task links, expiry and deadline alerts.
2. **Connected vendor lifecycle (the flagship).** Form intake, AI document review, privacy review, risk assessment with controls and evidence requests, contract request and execution, time-limited access, monitoring, offboarding with access revocation and preserved evidence.
3. **Complete the contract lifecycle.** Intake, templates, obligations, renewals, playbook review.
4. **Expand GRC.** Risk register, exceptions, issues and remediation, policies and attestations.
5. **Strengthen Vault.** Access reviews, recovery, independent security review.
6. **Advanced security and AI.** Secrets manager, machine identities, privileged access, agent identities, semantic retrieval, evaluation harness, model-written plans.

### Proposed first commercial release (R1), SME focus

**In scope:** the connected vendor lifecycle for small and mid-size businesses.
- Vendor registration through forms; document extraction with human review.
- Privacy review and DPIA screening for vendors that handle personal data.
- Advisory risk assessment, with human-set final tier.
- Basic contract request, approval and signature using the existing Contracts module.
- Time-limited access requests through Vault, with human approval and automatic expiry.
- Offboarding that revokes access and preserves evidence.
- Audit trail and AI activity ledger visible to the customer.
- AI plans always require human approval.

**Explicitly out of R1:** secrets manager, privileged access management, agent credentials, jurisdiction rule catalogue, notices and consent, discovery connectors, semantic retrieval, cross-product integrations.

**R1 exit criteria (proposal):** one scripted vendor goes from registration to offboarding across all modules in a single correlated trail; no step lets AI act without a recorded human approval; tenant-isolation and authorization tests cover every new link; at least three design-partner customers have run it on real vendors.

**R2:** contract lifecycle depth, GRC risk register and exceptions, Vault access reviews, notices and consent.
**R3 (enterprise):** secrets manager, machine identities, privileged access in stages, agent governance, integrations with other Rooman products.

---

## 8. Editions

| Capability | SME edition | Enterprise edition |
|---|---|---|
| Vendor lifecycle workflow | Guided, defaults on | Configurable stages and approvers |
| Contracts | Request, approve, sign, renew reminders | Playbooks, negotiation analytics, obligations |
| Privacy | Records, DSAR, incidents, DPIA | Discovery, transfers, jurisdiction packs |
| GRC | Frameworks and evidence coverage | Risk register, control testing, audit management |
| Vault | Business vault, time-limited vendor access | Secrets, machine identities, privileged access |
| AI | Approved plans, ledger | Agent governance, private model routing, evaluation |
| Administration | Defaults | Custom roles, SSO, regions |

The billing module already exists, so edition limits can reuse it. The edition split itself is a product decision still to be made.

---

## 9. Engineering and delivery status (what leadership should know)

- The platform base (`main`) is at migration `0035`. Slices 1-4 add migrations `0036`-`0038` on stacked, unmerged branches: pull requests #17, #18 and #19 are open, and slice 4 is pushed without a pull request.
- Continuous integration is switched off, so the stacked work has been verified only by local runs. The last full local run on the stacked branch: 308 integration tests passed and 2 failed; those 2 were fixed and the migration tests were re-run separately (13 of 13 passed) but the whole suite was not run again. Unit and security: 320 passed. Frontend: 95 passed under a non-default test setting.
- Known debt carried from `main`: 6 type-check errors and some lint and formatting findings in files not touched by the AI work. They will fail checks once CI is re-enabled.
- On this development machine the frontend test runner fails to load tests under its default setting; this is unexplained and should be checked on a clean machine or in CI.
- No language model is in any agent yet. Provider and model policy is undecided (section 10).

---

## 10. Risks and open decisions

| # | Decision or risk | Why it matters |
|---|---|---|
| 1 | Model provider and routing policy (private-first, approved cloud, data classes allowed to leave) | Blocks model-written plans and any customer assurance about data handling |
| 2 | Jurisdiction scope: India first (DPDP) or multi-jurisdiction | Shapes the privacy and incident rules; today the 72-hour window is only a default |
| 3 | Ownership of legal and framework text (criteria wording, clause libraries) | Mapping and drafting quality depend on it; none is bundled |
| 4 | Vault security review before production secrets | A cryptographic design and independent review are prerequisites, not tasks to fold into features |
| 5 | SME and enterprise packaging | Decides what R1 hides or defaults |
| 6 | Commercial validation | Competitor comparisons do not prove customers will pay; design-partner interviews are needed before R2 and R3 |
| 7 | Scope growth | The documents describe several enterprise products; R1 must stay the connected vendor lifecycle |
| 8 | Cross-product integration | Needs APIs, events, shared identifiers and authorization that are not yet defined |

---

## 11. Recommended next steps

1. Review and decide sections 7 (R1 scope), 8 (editions) and 10 (open decisions).
2. Re-enable continuous integration and clear the carried-over debt so every later change is checked automatically.
3. Merge the open slices in order (#17, #18, #19, then slice 4), or agree to pause merging until R1 scope is settled.
4. Build the entity link layer and the connected vendor lifecycle as the next engineering milestone.
5. Recruit design-partner customers for R1 validation.
