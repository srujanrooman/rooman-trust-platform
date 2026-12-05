import { apiFetch, postJson } from '../../services/api'
import type {
  ComplianceControl,
  ControlCreateIn,
  ControlUpdateIn,
  DeletionAssessment,
  DeletionAssessmentCreateIn,
  DsarCompleteIn,
  DsarCreateIn,
  DsarRejectIn,
  DsarVerifyIdentityIn,
  EvidenceItem,
  EvidenceRegisterJsonIn,
  EvidenceVerifyIn,
  LegalHold,
  LegalHoldCreateIn,
  LegalHoldReleaseIn,
  ListResponse,
  PrivacyRequest,
  ProcessingRecord,
  ProcessingRecordCreateIn,
  ProcessingRecordUpdateIn,
  RetentionRule,
  RetentionRuleCreateIn,
} from './types'

function buildQuery(params?: Record<string, string | number | undefined>): string {
  if (!params) return ''
  const qs = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== '') qs.set(k, String(v))
  }
  const s = qs.toString()
  return s ? `?${s}` : ''
}

// Processing Inventory
export const listProcessingRecords = (params?: {
  status?: string
  data_classification?: string
  limit?: number
  offset?: number
}): Promise<ListResponse<ProcessingRecord>> =>
  apiFetch<ListResponse<ProcessingRecord>>(
    `/api/v1/privacy/processing-records${buildQuery(params)}`,
  )

export const createProcessingRecord = (body: ProcessingRecordCreateIn): Promise<ProcessingRecord> =>
  postJson<ProcessingRecord>('/api/v1/privacy/processing-records', body)

export const getProcessingRecord = (recordId: string): Promise<ProcessingRecord> =>
  apiFetch<ProcessingRecord>(`/api/v1/privacy/processing-records/${recordId}`)

export const updateProcessingRecord = (
  recordId: string,
  body: ProcessingRecordUpdateIn,
): Promise<ProcessingRecord> =>
  apiFetch<ProcessingRecord>(`/api/v1/privacy/processing-records/${recordId}`, {
    method: 'PATCH',
    body: JSON.stringify(body),
  })

// Retention Rules
export const listRetentionRules = (params?: {
  status?: string
  module_scope?: string
  data_class?: string
  limit?: number
  offset?: number
}): Promise<ListResponse<RetentionRule>> =>
  apiFetch<ListResponse<RetentionRule>>(`/api/v1/privacy/retention-rules${buildQuery(params)}`)

export const createRetentionRule = (body: RetentionRuleCreateIn): Promise<RetentionRule> =>
  postJson<RetentionRule>('/api/v1/privacy/retention-rules', body)

export const getRetentionRule = (ruleId: string): Promise<RetentionRule> =>
  apiFetch<RetentionRule>(`/api/v1/privacy/retention-rules/${ruleId}`)

export const activateRetentionRule = (ruleId: string): Promise<RetentionRule> =>
  postJson<RetentionRule>(`/api/v1/privacy/retention-rules/${ruleId}/activate`)

export const retireRetentionRule = (ruleId: string): Promise<RetentionRule> =>
  postJson<RetentionRule>(`/api/v1/privacy/retention-rules/${ruleId}/retire`)

// Legal Holds
export const listLegalHolds = (params?: {
  status?: string
  scope_module?: string
  limit?: number
  offset?: number
}): Promise<ListResponse<LegalHold>> =>
  apiFetch<ListResponse<LegalHold>>(`/api/v1/privacy/legal-holds${buildQuery(params)}`)

export const placeLegalHold = (body: LegalHoldCreateIn): Promise<LegalHold> =>
  postJson<LegalHold>('/api/v1/privacy/legal-holds', body)

export const getLegalHold = (holdId: string): Promise<LegalHold> =>
  apiFetch<LegalHold>(`/api/v1/privacy/legal-holds/${holdId}`)

export const releaseLegalHold = (holdId: string, body: LegalHoldReleaseIn): Promise<LegalHold> =>
  postJson<LegalHold>(`/api/v1/privacy/legal-holds/${holdId}/release`, body)

// Deletion Assessments (dry-run only in Step 19)
export const listDeletionAssessments = (params?: {
  status?: string
  scope_module?: string
  limit?: number
  offset?: number
}): Promise<ListResponse<DeletionAssessment>> =>
  apiFetch<ListResponse<DeletionAssessment>>(
    `/api/v1/privacy/deletion-assessments${buildQuery(params)}`,
  )

export const createDeletionAssessment = (
  body: DeletionAssessmentCreateIn,
): Promise<DeletionAssessment> =>
  postJson<DeletionAssessment>('/api/v1/privacy/deletion-assessments', {
    ...body,
    dry_run: true,
  })

export const getDeletionAssessment = (assessmentId: string): Promise<DeletionAssessment> =>
  apiFetch<DeletionAssessment>(`/api/v1/privacy/deletion-assessments/${assessmentId}`)

// Compliance Controls & Evidence
export const listControls = (params?: {
  framework?: string
  status?: string
  limit?: number
  offset?: number
}): Promise<ListResponse<ComplianceControl>> =>
  apiFetch<ListResponse<ComplianceControl>>(`/api/v1/privacy/controls${buildQuery(params)}`)

export const createControl = (body: ControlCreateIn): Promise<ComplianceControl> =>
  postJson<ComplianceControl>('/api/v1/privacy/controls', body)

export const getControl = (controlId: string): Promise<ComplianceControl> =>
  apiFetch<ComplianceControl>(`/api/v1/privacy/controls/${controlId}`)

export const updateControl = (
  controlId: string,
  body: ControlUpdateIn,
): Promise<ComplianceControl> =>
  apiFetch<ComplianceControl>(`/api/v1/privacy/controls/${controlId}`, {
    method: 'PATCH',
    body: JSON.stringify(body),
  })

export const listControlEvidence = (
  controlId: string,
  params?: { status?: string; limit?: number; offset?: number },
): Promise<ListResponse<EvidenceItem>> =>
  apiFetch<ListResponse<EvidenceItem>>(
    `/api/v1/privacy/controls/${controlId}/evidence${buildQuery(params)}`,
  )

export const registerControlEvidence = (
  controlId: string,
  payload: EvidenceRegisterJsonIn | FormData,
): Promise<EvidenceItem> =>
  payload instanceof FormData
    ? apiFetch<EvidenceItem>(`/api/v1/privacy/controls/${controlId}/evidence`, {
        method: 'POST',
        body: payload,
      })
    : postJson<EvidenceItem>(`/api/v1/privacy/controls/${controlId}/evidence`, payload)

export const getEvidenceItem = (evidenceId: string): Promise<EvidenceItem> =>
  apiFetch<EvidenceItem>(`/api/v1/privacy/evidence/${evidenceId}`)

export const verifyEvidenceItem = (
  evidenceId: string,
  body?: EvidenceVerifyIn,
): Promise<EvidenceItem> =>
  postJson<EvidenceItem>(`/api/v1/privacy/evidence/${evidenceId}/verify`, body ?? {})

// DSARs (Privacy Requests)
export const listPrivacyRequests = (params?: {
  status?: string
  kind?: string
  limit?: number
  offset?: number
}): Promise<ListResponse<PrivacyRequest>> =>
  apiFetch<ListResponse<PrivacyRequest>>(`/api/v1/privacy/requests${buildQuery(params)}`)

export const createPrivacyRequest = (body: DsarCreateIn): Promise<PrivacyRequest> =>
  postJson<PrivacyRequest>('/api/v1/privacy/requests', body)

export const getPrivacyRequest = (requestId: string): Promise<PrivacyRequest> =>
  apiFetch<PrivacyRequest>(`/api/v1/privacy/requests/${requestId}`)

export const listRequestEvidence = (
  requestId: string,
  params?: { status?: string; limit?: number; offset?: number },
): Promise<ListResponse<EvidenceItem>> =>
  apiFetch<ListResponse<EvidenceItem>>(
    `/api/v1/privacy/requests/${requestId}/evidence${buildQuery(params)}`,
  )

export const registerRequestEvidence = (
  requestId: string,
  payload: EvidenceRegisterJsonIn | FormData,
): Promise<EvidenceItem> =>
  payload instanceof FormData
    ? apiFetch<EvidenceItem>(`/api/v1/privacy/requests/${requestId}/evidence`, {
        method: 'POST',
        body: payload,
      })
    : postJson<EvidenceItem>(`/api/v1/privacy/requests/${requestId}/evidence`, payload)

export const verifyRequestIdentity = (
  requestId: string,
  body: DsarVerifyIdentityIn,
): Promise<PrivacyRequest> =>
  postJson<PrivacyRequest>(`/api/v1/privacy/requests/${requestId}/verify-identity`, body)

export const startPrivacyRequest = (requestId: string): Promise<PrivacyRequest> =>
  postJson<PrivacyRequest>(`/api/v1/privacy/requests/${requestId}/start`)

export const rejectPrivacyRequest = (
  requestId: string,
  body: DsarRejectIn,
): Promise<PrivacyRequest> =>
  postJson<PrivacyRequest>(`/api/v1/privacy/requests/${requestId}/reject`, body)

export const completePrivacyRequest = (
  requestId: string,
  body: DsarCompleteIn,
): Promise<PrivacyRequest> =>
  postJson<PrivacyRequest>(`/api/v1/privacy/requests/${requestId}/complete`, body)

export const closePrivacyRequest = (requestId: string): Promise<PrivacyRequest> =>
  postJson<PrivacyRequest>(`/api/v1/privacy/requests/${requestId}/close`)
