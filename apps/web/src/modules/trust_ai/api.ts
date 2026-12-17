import { apiFetch, postJson } from '../../services/api'
import type {
  AiApplyStatus,
  AiDataClassification,
  AiHumanReviewStatus,
  AiJobStatus,
  AiJobView,
  AiLedgerEntry,
  AiModule,
  AiPlanView,
  AiResultDetail,
  AiResultReviewResponse,
  AiReviewDecision,
  AiReviewQueueResponse,
  AiRoutingPolicy,
  AiUsageSummary,
  TenantCurrent,
} from './types'

export function createAiJob(
  body: {
    task_key: string
    subject_module: string
    subject_id: string
    source_document_ids?: string[]
    data_classification?: AiDataClassification
  },
  idempotencyKey: string,
): Promise<AiJobView> {
  return apiFetch<AiJobView>('/api/v1/ai/jobs', {
    method: 'POST',
    headers: { 'Idempotency-Key': idempotencyKey },
    body: JSON.stringify(body),
  })
}

export function listAiJobs(params?: {
  status?: AiJobStatus
  task_key?: string
  limit?: number
}): Promise<{ items: AiJobView[] }> {
  const qs = new URLSearchParams()
  if (params?.status) qs.set('status', params.status)
  if (params?.task_key) qs.set('task_key', params.task_key)
  if (params?.limit !== undefined) qs.set('limit', String(params.limit))
  const suffix = qs.toString() ? `?${qs.toString()}` : ''
  return apiFetch<{ items: AiJobView[] }>(`/api/v1/ai/jobs${suffix}`)
}

export function getAiJob(jobId: string): Promise<AiJobView> {
  return apiFetch<AiJobView>(`/api/v1/ai/jobs/${jobId}`)
}

export function cancelAiJob(jobId: string): Promise<AiJobView> {
  return postJson<AiJobView>(`/api/v1/ai/jobs/${jobId}/cancel`)
}

export function getAiUsage(): Promise<AiUsageSummary> {
  return apiFetch<AiUsageSummary>('/api/v1/ai/usage')
}

export function getAiReviewQueue(params?: {
  subject_module?: AiModule
  task_key?: string
  human_review_status?: AiHumanReviewStatus | 'all'
  apply_status?: AiApplyStatus
  subject_id?: string
  date_from?: string
  date_to?: string
  limit?: number
  offset?: number
}): Promise<AiReviewQueueResponse> {
  const qs = new URLSearchParams()
  if (params?.subject_module) qs.set('subject_module', params.subject_module)
  if (params?.task_key) qs.set('task_key', params.task_key)
  if (params?.human_review_status) qs.set('human_review_status', params.human_review_status)
  if (params?.apply_status) qs.set('apply_status', params.apply_status)
  if (params?.subject_id) qs.set('subject_id', params.subject_id)
  if (params?.date_from) qs.set('date_from', params.date_from)
  if (params?.date_to) qs.set('date_to', params.date_to)
  if (params?.limit !== undefined) qs.set('limit', String(params.limit))
  if (params?.offset !== undefined) qs.set('offset', String(params.offset))
  const suffix = qs.toString() ? `?${qs.toString()}` : ''
  return apiFetch<AiReviewQueueResponse>(`/api/v1/ai/review-queue${suffix}`)
}

export function getAiResultDetail(resultId: string): Promise<AiResultDetail> {
  return apiFetch<AiResultDetail>(`/api/v1/ai/results/${resultId}`)
}

export function reviewAiResult(
  resultId: string,
  body: {
    decision: AiReviewDecision
    edited_output?: Record<string, unknown>
    reason?: string
    apply_to_record?: boolean
    finding_index?: number
  },
): Promise<AiResultReviewResponse> {
  return postJson<AiResultReviewResponse>(`/api/v1/ai/results/${resultId}/review`, body)
}

export function getCurrentTenant(): Promise<TenantCurrent> {
  return apiFetch<TenantCurrent>('/api/v1/tenants/current')
}

export function updateTenantAiRoutingPolicy(
  ai_routing_policy: AiRoutingPolicy,
): Promise<TenantCurrent> {
  return apiFetch<TenantCurrent>('/api/v1/tenants/current/settings', {
    method: 'PUT',
    body: JSON.stringify({ ai_routing_policy }),
  })
}

export const listAiPlans = (status?: string): Promise<{ items: AiPlanView[] }> =>
  apiFetch<{ items: AiPlanView[] }>(
    `/api/v1/ai/plans${status ? `?status=${encodeURIComponent(status)}` : ''}`,
  )

export const getAiPlan = (id: string): Promise<AiPlanView> =>
  apiFetch<AiPlanView>(`/api/v1/ai/plans/${id}`)

export const decideAiPlan = (
  id: string,
  action: 'approve' | 'reject' | 'execute' | 'cancel',
  reason?: string,
): Promise<AiPlanView> =>
  postJson<AiPlanView>(
    `/api/v1/ai/plans/${id}/${action}`,
    action === 'approve' || action === 'reject' ? { reason: reason ?? null } : undefined,
  )

export const getAiLedger = (): Promise<{ items: AiLedgerEntry[] }> =>
  apiFetch<{ items: AiLedgerEntry[] }>('/api/v1/ai/ledger?limit=50')
