export type AiModule = 'vendors' | 'contracts' | 'forms'
export type AiAllModule = AiModule | 'privacy_compliance'

export type AiJobStatus =
  'queued' | 'running' | 'needs_review' | 'succeeded' | 'rejected_invalid' | 'failed' | 'cancelled'

export type AiValidationStatus = 'valid' | 'invalid'
export type AiHumanReviewStatus = 'pending' | 'accepted' | 'edited' | 'rejected' | 'not_required'
export type AiReviewDecision = 'accepted' | 'edited' | 'rejected'
export type AiApplyStatus = 'not_applicable' | 'applied' | 'apply_failed'
export type AiRoutingPolicy = 'private_only' | 'cloud_allowed'
export type AiDataClassification = 'public' | 'internal' | 'confidential' | 'restricted'

export interface AiTaskMetadata {
  task_key: string
  label: string
  subject_module: AiAllModule
  subject_kind: string
  allow_cloud: boolean
  requires_human_review: boolean
  apply_supported: boolean
  has_summary: boolean
}

/**
 * Mirrors backend `TASK_REGISTRY` (`backend/src/trust/modules/trust_ai/tasks.py`).
 * UX metadata only; the backend remains authoritative for task validation and apply eligibility.
 */
export const AI_TASK_REGISTRY: Record<string, AiTaskMetadata> = {
  vendor_document_extraction: {
    task_key: 'vendor_document_extraction',
    label: 'Vendor Document Extraction',
    subject_module: 'vendors',
    subject_kind: 'vendor',
    allow_cloud: false,
    requires_human_review: true,
    apply_supported: true,
    has_summary: false,
  },
  missing_document_detection: {
    task_key: 'missing_document_detection',
    label: 'Missing Document Detection',
    subject_module: 'vendors',
    subject_kind: 'vendor',
    allow_cloud: true,
    requires_human_review: true,
    apply_supported: false,
    has_summary: false,
  },
  vendor_risk_summary: {
    task_key: 'vendor_risk_summary',
    label: 'Vendor Risk Summary',
    subject_module: 'vendors',
    subject_kind: 'vendor',
    allow_cloud: false,
    requires_human_review: true,
    apply_supported: false,
    has_summary: true,
  },
  vendor_document_consistency: {
    task_key: 'vendor_document_consistency',
    label: 'Vendor Document Consistency',
    subject_module: 'vendors',
    subject_kind: 'vendor',
    allow_cloud: false,
    requires_human_review: true,
    apply_supported: false,
    has_summary: false,
  },
  vendor_profile_summary: {
    task_key: 'vendor_profile_summary',
    label: 'Vendor Profile Summary',
    subject_module: 'vendors',
    subject_kind: 'vendor',
    allow_cloud: false,
    requires_human_review: true,
    apply_supported: false,
    has_summary: true,
  },
  contract_clause_identification: {
    task_key: 'contract_clause_identification',
    label: 'Contract Clause Identification',
    subject_module: 'contracts',
    subject_kind: 'contract',
    allow_cloud: true,
    requires_human_review: true,
    apply_supported: true,
    has_summary: false,
  },
  contract_comparison: {
    task_key: 'contract_comparison',
    label: 'Contract Comparison',
    subject_module: 'contracts',
    subject_kind: 'contract',
    allow_cloud: true,
    requires_human_review: true,
    apply_supported: false,
    has_summary: true,
  },
  contract_risk_summary: {
    task_key: 'contract_risk_summary',
    label: 'Contract Risk Summary',
    subject_module: 'contracts',
    subject_kind: 'contract',
    allow_cloud: true,
    requires_human_review: true,
    apply_supported: false,
    has_summary: true,
  },
  contract_obligation_extraction: {
    task_key: 'contract_obligation_extraction',
    label: 'Contract Obligation Extraction',
    subject_module: 'contracts',
    subject_kind: 'contract',
    allow_cloud: true,
    requires_human_review: true,
    apply_supported: false,
    has_summary: false,
  },
  contract_summary: {
    task_key: 'contract_summary',
    label: 'Contract Summary',
    subject_module: 'contracts',
    subject_kind: 'contract',
    allow_cloud: true,
    requires_human_review: true,
    apply_supported: false,
    has_summary: true,
  },
  contract_metadata_extraction: {
    task_key: 'contract_metadata_extraction',
    label: 'Contract Metadata Extraction',
    subject_module: 'contracts',
    subject_kind: 'contract',
    allow_cloud: true,
    requires_human_review: true,
    apply_supported: false,
    has_summary: false,
  },
  form_response_analysis: {
    task_key: 'form_response_analysis',
    label: 'Form Response Analysis',
    subject_module: 'forms',
    subject_kind: 'form_submission',
    allow_cloud: false,
    requires_human_review: true,
    apply_supported: false,
    has_summary: false,
  },
  form_validation_assistance: {
    task_key: 'form_validation_assistance',
    label: 'Form Validation Assistance',
    subject_module: 'forms',
    subject_kind: 'form_submission',
    allow_cloud: false,
    requires_human_review: false,
    apply_supported: false,
    has_summary: false,
  },
  form_submission_summary: {
    task_key: 'form_submission_summary',
    label: 'Form Submission Summary',
    subject_module: 'forms',
    subject_kind: 'form_submission',
    allow_cloud: false,
    requires_human_review: true,
    apply_supported: false,
    has_summary: true,
  },
  form_evidence_consistency: {
    task_key: 'form_evidence_consistency',
    label: 'Form Evidence Consistency',
    subject_module: 'forms',
    subject_kind: 'form_submission',
    allow_cloud: false,
    requires_human_review: true,
    apply_supported: false,
    has_summary: false,
  },
}

export function getTaskLabel(taskKey: string): string {
  return AI_TASK_REGISTRY[taskKey]?.label ?? taskKey
}

export interface AiJobView {
  id: string
  task_key: string
  task_version: number
  subject_module: string
  subject_kind: string
  subject_id: string
  source_document_ids: string[]
  requested_by: string
  routing_policy: AiRoutingPolicy
  status: AiJobStatus
  error_code: string | null
  created_at: string
  completed_at: string | null
  result?: {
    id: string
    output_json: Record<string, unknown>
    confidence: number
    validation_status: AiValidationStatus
    human_review_status: AiHumanReviewStatus
    apply_status: AiApplyStatus
    provenance: Record<string, unknown>
    created_at: string
  }
}

export interface AiUsageSummary {
  period_key: string
  jobs_reserved: number
  tokens_reserved: number
  jobs_limit: number
  tokens_limit: number
}

export interface AiQueueItem {
  result_id: string
  job_id: string
  task_key: string
  subject_module: AiModule
  subject_kind: string
  subject_id: string
  validation_status: AiValidationStatus
  human_review_status: AiHumanReviewStatus
  apply_status: AiApplyStatus
  apply_supported: boolean
  confidence: number
  finding_count: number
  citation_count: number
  source_document_ids: string[]
  created_at: string
  applied_at: string | null
}

export interface AiReviewQueueResponse {
  items: AiQueueItem[]
  total: number
  limit: number
  offset: number
  summary: {
    by_module: Record<string, number>
    by_review_status: Record<string, number>
  }
}

export interface AiCitation {
  source_document_id?: string
  page_no?: number
  chunk_id?: string
  excerpt?: string
  [key: string]: unknown
}

export interface AiReviewEntry {
  id: string
  reviewer_id: string
  decision: AiReviewDecision
  edited_output: Record<string, unknown> | null
  reason: string | null
  reviewed_at: string
}

export interface AiSafeProvenance {
  provider_id?: string
  model_id?: string
  model_version?: string
  prompt_template_id?: string
  prompt_template_version?: number
  prompt_body_hash?: string
  routing_decision?: string
  redactions?: Record<string, number>
  source_document_ids?: string[]
  baseline_refs?: {
    kind?: string
    id?: string
    version_no?: number
    status?: string
    body_sha256?: string
  }[]
}

export interface AiResultDetail {
  result_id: string
  job_id: string
  task_key: string
  subject_module: AiModule
  subject_kind: string
  subject_id: string
  validation_status: AiValidationStatus
  human_review_status: AiHumanReviewStatus
  apply_status: AiApplyStatus
  apply_supported: boolean
  confidence: number
  confidence_advisory_note: string
  summary: string | null
  findings: Record<string, unknown>[]
  citations: AiCitation[]
  provenance: AiSafeProvenance
  reviews: AiReviewEntry[]
  created_at: string
  applied_at: string | null
  is_stale: boolean
  stale_reason: string | null
}

export interface AiResultReviewResponse {
  result_id: string
  job_id: string
  human_review_status: AiHumanReviewStatus
  apply_status: AiApplyStatus
  selected_finding_index?: number
}

export interface TenantCurrent {
  id: string
  name: string
  slug: string
  status: string
  vendor_four_eyes: boolean
  contract_four_eyes: boolean
  contract_approval_threshold: number
  ai_routing_policy: AiRoutingPolicy
}

// ---- AI action plans (slice 1) -------------------------------------------------------

export type AiPlanStatus =
  | 'proposed'
  | 'approved'
  | 'rejected'
  | 'cancelled'
  | 'executing'
  | 'verified'
  | 'partial'
  | 'failed'

export interface AiPlanStep {
  id: string
  seq: number
  tool_key: string
  tier: number
  args: Record<string, unknown>
  rationale: string
  status: 'pending' | 'succeeded' | 'failed' | 'skipped'
  result: Record<string, unknown> | null
  error: string | null
  verified: boolean
  executed_at: string | null
}

export interface AiPlanEnvelope {
  understood: string
  sources: { ref: string; kind: string; record_id: string; version?: string | null }[]
  verified: { text: string; source_ref: string }[]
  inferred: { text: string; basis: string; confidence?: number | null }[]
  recommendation: string
  needs_human: string[]
  outcome?: { status: string } | null
}

export interface AiPlanEvent {
  id: string
  event: string
  actor_kind: string
  actor_id: string | null
  step_id: string | null
  detail: Record<string, unknown>
  created_at: string | null
}

export interface AiPlanView {
  id: string
  title: string
  goal: string
  status: AiPlanStatus
  proposed_by_kind: 'human' | 'ai'
  agent_key: string | null
  requested_by: string
  decided_by: string | null
  decision_reason: string | null
  envelope: AiPlanEnvelope
  created_at: string | null
  steps: AiPlanStep[]
  events?: AiPlanEvent[]
}

export interface AiLedgerEntry {
  id: string
  plan_id: string
  event: string
  actor_kind: string
  actor_id: string | null
  detail: Record<string, unknown>
  created_at: string | null
}
