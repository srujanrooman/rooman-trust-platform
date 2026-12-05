export type LawfulBasis =
  | 'consent'
  | 'contract'
  | 'legal_obligation'
  | 'vital_interests'
  | 'public_task'
  | 'legitimate_interests'

export type DataClassification = 'public' | 'internal' | 'confidential' | 'restricted'
export type ProcessingRecordStatus = 'draft' | 'active' | 'retired'

export interface ProcessingRecord {
  id: string
  record_key: string
  name: string
  purpose: string
  lawful_basis: LawfulBasis
  lawful_basis_notes: string | null
  consent_mechanism: string | null
  data_categories: string[]
  data_subjects: string[]
  data_classification: DataClassification
  owner_department: string
  cloud_ai_eligible: boolean
  cross_border_transfer: boolean
  transfer_safeguards: string | null
  retention_rule_id: string | null
  status: ProcessingRecordStatus
  created_by: string
  created_at: string
  updated_at: string
}

export interface ProcessingRecordCreateIn {
  record_key: string
  name: string
  purpose: string
  lawful_basis: LawfulBasis
  data_categories: string[]
  data_subjects: string[]
  data_classification: DataClassification
  owner_department: string
  status?: ProcessingRecordStatus
  lawful_basis_notes?: string | null
  consent_mechanism?: string | null
  cloud_ai_eligible?: boolean
  cross_border_transfer?: boolean
  transfer_safeguards?: string | null
  retention_rule_id?: string | null
}

export interface ProcessingRecordUpdateIn {
  name?: string
  purpose?: string
  lawful_basis?: LawfulBasis
  lawful_basis_notes?: string | null
  consent_mechanism?: string | null
  data_categories?: string[]
  data_subjects?: string[]
  data_classification?: DataClassification
  owner_department?: string
  cloud_ai_eligible?: boolean
  cross_border_transfer?: boolean
  transfer_safeguards?: string | null
  retention_rule_id?: string | null
  status?: ProcessingRecordStatus
}

export type RetentionAction = 'archive' | 'anonymize' | 'delete'
export type RetentionRuleStatus = 'draft' | 'active' | 'superseded' | 'retired'
export type PrivacyModuleScope = 'vendors' | 'contracts' | 'forms' | 'documents' | 'all'

export const ANCHOR_EVENTS_BY_SCOPE: Record<PrivacyModuleScope, readonly string[]> = {
  vendors: ['vendor_decided', 'vendor_offboarded'],
  contracts: ['contract_terminated', 'contract_expired'],
  forms: ['submission_submitted', 'submission_decided'],
  documents: ['extraction_deactivated'],
  all: ['owner_adapter_lifecycle'],
}

export interface RetentionRule {
  id: string
  rule_key: string
  version: number
  module_scope: PrivacyModuleScope | string
  data_class: string
  anchor_event: string
  retention_days: number
  action: RetentionAction
  priority: number
  effective_from: string
  effective_to: string | null
  status: RetentionRuleStatus
  created_by: string
  created_at: string
}

export interface RetentionRuleCreateIn {
  rule_key: string
  module_scope: PrivacyModuleScope | string
  data_class: string
  anchor_event: string
  retention_days: number
  action: RetentionAction
  priority?: number
}

export interface LegalHold {
  id: string
  hold_code: string
  scope_module: PrivacyModuleScope | string
  scope_subject_id: string | null
  scope_subject_ref: string | null
  reason_code: string
  reason: string | null
  status: 'active' | 'released'
  placed_by: string
  placed_at: string
  released_by: string | null
  released_at: string | null
  release_reason: string | null
}

export interface LegalHoldCreateIn {
  hold_code: string
  scope_module: PrivacyModuleScope | string
  reason_code: string
  reason: string
  scope_subject_id?: string | null
  scope_subject_ref?: string | null
  notes?: string | null
}

export interface LegalHoldReleaseIn {
  release_reason: string
  notes?: string | null
}

export type DeletionAssessmentStatus =
  | 'planned'
  | 'dry_run_completed'
  | 'blocked_by_hold'
  | 'conflict_manual_review'
  | 'stale'
  | 'awaiting_owner_consumer'

export interface DeletionAssessment {
  id: string
  privacy_request_id: string | null
  retention_rule_id: string | null
  scope_module: string
  subject_id: string | null
  subject_ref: string
  retention_start_at: string | null
  retention_expires_at: string | null
  dry_run: true
  hold_blocked: boolean
  blocking_hold_ids: string[]
  conflict_rule_ids: string[]
  stale_reevaluation_required: boolean
  idempotency_key: string | null
  status: DeletionAssessmentStatus
  summary_json: Record<string, unknown>
  assessed_at: string
  created_by: string
  created_at: string
}

export interface DeletionAssessmentCreateIn {
  scope_module: string
  subject_ref: string
  subject_id?: string | null
  privacy_request_id?: string | null
  retention_rule_id?: string | null
  data_class?: string | null
  idempotency_key?: string | null
  as_of?: string | null
  dry_run?: true
}

export type ControlStatus = 'not_started' | 'in_progress' | 'implemented' | 'needs_review'

export interface ComplianceControl {
  id: string
  control_code: string
  framework: string
  title: string
  description: string
  owner_user_id: string | null
  status: ControlStatus
  created_by: string
  created_at: string
  updated_at: string
}

export interface ControlCreateIn {
  control_code: string
  framework: string
  title: string
  description: string
  owner_user_id?: string | null
  status?: ControlStatus
}

export interface ControlUpdateIn {
  framework?: string
  title?: string
  description?: string
  owner_user_id?: string | null
  status?: ControlStatus
}

export type EvidenceType = 'uploaded_file' | 'external_reference' | 'system_attestation'
export type EvidenceStatus = 'draft' | 'collected' | 'verified' | 'expired' | 'retired'

export interface EvidenceItem {
  id: string
  control_id: string | null
  privacy_request_id: string | null
  title: string
  evidence_type: EvidenceType
  file_name: string | null
  media_type: string | null
  byte_size: number | null
  sha256: string | null
  scan_status: string
  scan_detail: string | null
  external_ref: string | null
  valid_until: string | null
  status: EvidenceStatus
  collected_by: string
  collected_at: string
  verified_by: string | null
  verified_at: string | null
  verification_notes: string | null
  created_at: string
}

export interface EvidenceRegisterJsonIn {
  title: string
  evidence_type: EvidenceType
  external_ref?: string | null
  valid_until?: string | null
}

export interface EvidenceVerifyIn {
  verification_notes?: string | null
}

export type DsarKind = 'access' | 'erasure' | 'rectification' | 'portability' | 'restriction'
export type DsarStatus =
  | 'received'
  | 'identity_verified'
  | 'in_progress'
  | 'fulfilled'
  | 'partially_fulfilled'
  | 'rejected'
  | 'closed'

export type DsarReasonCode =
  | 'IDENTITY_UNVERIFIED'
  | 'DUPLICATE_REQUEST'
  | 'EXEMPT_STATUTORY'
  | 'LEGAL_HOLD_ACTIVE'
  | 'EXCESSIVE_OR_UNFOUNDED'
  | 'SUBJECT_NOT_FOUND'
  | 'REQUEST_WITHDRAWN'

export const DSAR_REASON_CODES: readonly DsarReasonCode[] = [
  'IDENTITY_UNVERIFIED',
  'DUPLICATE_REQUEST',
  'EXEMPT_STATUTORY',
  'LEGAL_HOLD_ACTIVE',
  'EXCESSIVE_OR_UNFOUNDED',
  'SUBJECT_NOT_FOUND',
  'REQUEST_WITHDRAWN',
]

export interface PrivacyRequest {
  id: string
  request_number: string
  kind: DsarKind
  subject_ref: string
  subject_email: string | null
  requester_name: string | null
  status: DsarStatus
  identity_verified_by: string | null
  identity_verified_at: string | null
  verification_method: string | null
  verification_notes: string | null
  due_at: string | null
  legal_hold_blocked: boolean
  blocking_hold_ids: string[]
  fulfilment_scope_json: Record<string, unknown> | null
  fulfilment_evidence_ref: string | null
  reason_code: DsarReasonCode | null
  outcome_reason: string | null
  closed_outcome: string | null
  created_by: string
  created_at: string
  updated_at: string
  closed_at: string | null
}

export interface DsarCreateIn {
  request_number: string
  kind: DsarKind
  subject_ref: string
  subject_email?: string | null
  requester_name?: string | null
  due_at?: string | null
}

export interface DsarVerifyIdentityIn {
  verification_method: string
  verification_notes?: string | null
}

export interface DsarRejectIn {
  reason_code: DsarReasonCode
  outcome_reason: string
}

export interface DsarCompleteIn {
  outcome: 'fulfilled' | 'partially_fulfilled'
  fulfilment_evidence_ref: string
  fulfilment_scope_json: Record<string, unknown>
  outcome_reason?: string | null
  reason_code?: DsarReasonCode | null
}

export interface ListResponse<T> {
  items: T[]
}
