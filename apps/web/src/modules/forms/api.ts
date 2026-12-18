import { API_BASE_URL, ApiError, apiFetch, getAccessToken, postJson } from '../../services/api'
import type {
  FormAttachment,
  FormCloneInput,
  FormCreateInput,
  FormDetail,
  FormListFilters,
  FormPaymentOrder,
  FormPortalConfig,
  FormPublishResult,
  FormSchema,
  FormSubmission,
  FormSubmissionComment,
  FormSubmissionDetail,
  FormSummary,
  FormUpdateInput,
  FormVersion,
  FormWebhook,
  FormWebhookDelivery,
  PlatformApiKey,
  PlatformIntegrationWebhook,
  PublicFormView,
  PublicLinkResult,
  QuizResultSummary,
  ReviewDecision,
  SubmissionListFilters,
} from './types'

export function listForms(filters: FormListFilters = {}): Promise<{ items: FormSummary[] }> {
  const params = new URLSearchParams()
  if (filters.status) params.set('status', filters.status)
  if (filters.category?.trim()) params.set('category', filters.category.trim())
  if (filters.is_template !== undefined) params.set('is_template', String(filters.is_template))
  const qs = params.toString()
  return apiFetch<{ items: FormSummary[] }>(`/api/v1/forms${qs ? `?${qs}` : ''}`)
}

export function getForm(formId: string): Promise<FormDetail> {
  return apiFetch<FormDetail>(`/api/v1/forms/${formId}`)
}

export function createForm(input: FormCreateInput): Promise<FormDetail> {
  return postJson<FormDetail>('/api/v1/forms', input)
}

export function updateForm(formId: string, input: FormUpdateInput): Promise<FormSummary> {
  return apiFetch<FormSummary>(`/api/v1/forms/${formId}`, {
    method: 'PATCH',
    body: JSON.stringify(input),
  })
}

export function saveDraftVersion(formId: string, schema: FormSchema): Promise<FormVersion> {
  return apiFetch<FormVersion>(`/api/v1/forms/${formId}/draft`, {
    method: 'PUT',
    body: JSON.stringify({ schema }),
  })
}

export function createNewVersion(formId: string, schema: FormSchema): Promise<FormVersion> {
  return postJson<FormVersion>(`/api/v1/forms/${formId}/versions`, { schema })
}

export function publishForm(formId: string, versionNo?: number): Promise<FormPublishResult> {
  return postJson<FormPublishResult>(
    `/api/v1/forms/${formId}/publish`,
    versionNo !== undefined ? { version_no: versionNo } : undefined,
  )
}

export function archiveForm(formId: string): Promise<FormSummary> {
  return postJson<FormSummary>(`/api/v1/forms/${formId}/archive`)
}

export function cloneFromTemplate(formId: string, input: FormCloneInput): Promise<FormSummary> {
  return postJson<FormSummary>(`/api/v1/forms/${formId}/clone`, input)
}

export function createSubmission(
  formId: string,
  input?: { answers?: Record<string, unknown>; vendor_id?: string },
): Promise<FormSubmission> {
  return postJson<FormSubmission>(`/api/v1/forms/${formId}/submissions`, input)
}

export function listSubmissions(
  filters: SubmissionListFilters = {},
): Promise<{ items: FormSubmission[] }> {
  const params = new URLSearchParams()
  if (filters.form_id?.trim()) params.set('form_id', filters.form_id.trim())
  if (filters.status) params.set('status', filters.status)
  if (filters.vendor_id?.trim()) params.set('vendor_id', filters.vendor_id.trim())
  if (filters.assigned_to?.trim()) params.set('assigned_to', filters.assigned_to.trim())
  if (filters.q?.trim()) params.set('q', filters.q.trim())
  if (filters.sort_by) params.set('sort_by', filters.sort_by)
  if (filters.sort_dir) params.set('sort_dir', filters.sort_dir)
  const qs = params.toString()
  return apiFetch<{ items: FormSubmission[] }>(`/api/v1/form-submissions${qs ? `?${qs}` : ''}`)
}

export function getSubmission(submissionId: string): Promise<FormSubmissionDetail> {
  return apiFetch<FormSubmissionDetail>(`/api/v1/form-submissions/${submissionId}`)
}

export function updateSubmissionDraft(
  submissionId: string,
  answers: Record<string, unknown>,
): Promise<FormSubmission> {
  return apiFetch<FormSubmission>(`/api/v1/form-submissions/${submissionId}/draft`, {
    method: 'PUT',
    body: JSON.stringify({ answers }),
  })
}

export function submitSubmission(
  submissionId: string,
  answers?: Record<string, unknown>,
): Promise<FormSubmission> {
  return postJson<FormSubmission>(
    `/api/v1/form-submissions/${submissionId}/submit`,
    answers !== undefined ? { answers } : undefined,
  )
}

export function reviewSubmission(
  submissionId: string,
  decision: ReviewDecision,
  reason?: string,
): Promise<FormSubmission> {
  return postJson<FormSubmission>(`/api/v1/form-submissions/${submissionId}/review`, {
    decision,
    reason: reason?.trim() || undefined,
  })
}

export async function uploadAttachment(
  submissionId: string,
  fieldKey: string,
  file: File,
): Promise<FormAttachment> {
  const body = new FormData()
  body.append('field_key', fieldKey)
  body.append('file', file)
  const res = await fetch(`${API_BASE_URL}/api/v1/form-submissions/${submissionId}/attachments`, {
    method: 'POST',
    body,
    credentials: 'include',
    headers: { Authorization: `Bearer ${getAccessToken() ?? ''}` },
  })
  if (!res.ok) {
    const p = (await res.json().catch(() => ({}))) as {
      detail?: string
      title?: string
      code?: string
    }
    throw new ApiError(
      res.status,
      typeof p.detail === 'string' ? p.detail : (p.title ?? 'Upload failed'),
      p.code,
    )
  }
  return (await res.json()) as FormAttachment
}

export function listAttachments(submissionId: string): Promise<{ items: FormAttachment[] }> {
  return apiFetch<{ items: FormAttachment[] }>(
    `/api/v1/form-submissions/${submissionId}/attachments`,
  )
}

export function retryAttachmentScan(attachmentId: string): Promise<FormAttachment> {
  return postJson<FormAttachment>(`/api/v1/form-attachments/${attachmentId}/retry-scan`)
}

export async function downloadAttachment(attachmentId: string): Promise<Blob> {
  const res = await fetch(`${API_BASE_URL}/api/v1/form-attachments/${attachmentId}/download`, {
    credentials: 'include',
    headers: { Authorization: `Bearer ${getAccessToken() ?? ''}` },
  })
  if (!res.ok) {
    const p = (await res.json().catch(() => ({}))) as {
      detail?: string
      title?: string
      code?: string
    }
    throw new ApiError(
      res.status,
      typeof p.detail === 'string' ? p.detail : (p.title ?? 'Download failed'),
      p.code,
    )
  }
  return res.blob()
}

export function enablePublicLink(formId: string, embedEnabled = true): Promise<PublicLinkResult> {
  return postJson<PublicLinkResult>(`/api/v1/forms/${formId}/public-link`, {
    embed_enabled: embedEnabled,
  })
}

export function disablePublicLink(
  formId: string,
): Promise<{ form_id: string; public_enabled: boolean }> {
  return apiFetch<{ form_id: string; public_enabled: boolean }>(
    `/api/v1/forms/${formId}/public-link`,
    { method: 'DELETE' },
  )
}

export async function getPublicForm(token: string): Promise<PublicFormView> {
  const res = await fetch(`${API_BASE_URL}/api/v1/public/forms/${encodeURIComponent(token)}`)
  if (!res.ok) {
    const p = (await res.json().catch(() => ({}))) as { detail?: string }
    throw new ApiError(res.status, p.detail ?? 'Public form unavailable')
  }
  return (await res.json()) as PublicFormView
}

export async function submitPublicForm(
  token: string,
  input: {
    answers: Record<string, unknown>
    respondent_email?: string
    client_submission_id?: string
    started_at?: string
  },
): Promise<{
  submission_id: string
  status: string
  thank_you_message: string
  redirect_url?: string | null
  quiz_result?: QuizResultSummary | null
}> {
  const res = await fetch(
    `${API_BASE_URL}/api/v1/public/forms/${encodeURIComponent(token)}/submissions`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(input),
    },
  )
  if (!res.ok) {
    const p = (await res.json().catch(() => ({}))) as { detail?: string }
    throw new ApiError(res.status, p.detail ?? 'Submission failed')
  }
  return (await res.json()) as {
    submission_id: string
    status: string
    thank_you_message: string
    redirect_url?: string | null
    quiz_result?: QuizResultSummary | null
  }
}

export async function downloadSubmissionsCsv(filters: SubmissionListFilters = {}): Promise<Blob> {
  const params = new URLSearchParams()
  if (filters.form_id?.trim()) params.set('form_id', filters.form_id.trim())
  if (filters.status) params.set('status', filters.status)
  if (filters.q?.trim()) params.set('q', filters.q.trim())
  const qs = params.toString()
  const res = await fetch(
    `${API_BASE_URL}/api/v1/form-submissions/export.csv${qs ? `?${qs}` : ''}`,
    { credentials: 'include', headers: { Authorization: `Bearer ${getAccessToken() ?? ''}` } },
  )
  if (!res.ok) throw new ApiError(res.status, 'CSV export failed')
  return res.blob()
}

export async function downloadSubmissionPdf(submissionId: string): Promise<Blob> {
  const res = await fetch(`${API_BASE_URL}/api/v1/form-submissions/${submissionId}/export.pdf`, {
    credentials: 'include',
    headers: { Authorization: `Bearer ${getAccessToken() ?? ''}` },
  })
  if (!res.ok) throw new ApiError(res.status, 'PDF export failed')
  return res.blob()
}

export async function downloadFormPdf(formId: string, versionNo?: number): Promise<Blob> {
  const qs = versionNo !== undefined ? `?version_no=${versionNo}` : ''
  const res = await fetch(`${API_BASE_URL}/api/v1/forms/${formId}/export.pdf${qs}`, {
    credentials: 'include',
    headers: { Authorization: `Bearer ${getAccessToken() ?? ''}` },
  })
  if (!res.ok) throw new ApiError(res.status, 'Form PDF export failed')
  return res.blob()
}

export function assignSubmission(
  submissionId: string,
  assigneeId: string | null,
): Promise<{ id: string; assigned_to: string | null }> {
  return postJson<{ id: string; assigned_to: string | null }>(
    `/api/v1/form-submissions/${submissionId}/assign`,
    { assignee_id: assigneeId },
  )
}

export function delegateApprovalStage(
  submissionId: string,
  stageNo: number,
  toUserId: string,
): Promise<{ submission_id: string; stage_no: number; delegated_to_user_id: string }> {
  return postJson<{ submission_id: string; stage_no: number; delegated_to_user_id: string }>(
    `/api/v1/form-submissions/${submissionId}/approvals/${stageNo}/delegate`,
    { to_user_id: toUserId },
  )
}

export function listSubmissionComments(
  submissionId: string,
): Promise<{ items: FormSubmissionComment[] }> {
  return apiFetch<{ items: FormSubmissionComment[] }>(
    `/api/v1/form-submissions/${submissionId}/comments`,
  )
}

export function addSubmissionComment(
  submissionId: string,
  body: string,
  isInternal = true,
): Promise<FormSubmissionComment> {
  return postJson<FormSubmissionComment>(`/api/v1/form-submissions/${submissionId}/comments`, {
    body,
    is_internal: isInternal,
  })
}

export function createWebhook(
  formId: string,
  url: string,
  events?: string[],
): Promise<FormWebhook> {
  return postJson<FormWebhook>(`/api/v1/forms/${formId}/webhooks`, { url, events })
}

export function listWebhooks(formId: string): Promise<{ items: FormWebhook[] }> {
  return apiFetch<{ items: FormWebhook[] }>(`/api/v1/forms/${formId}/webhooks`)
}

export function listWebhookDeliveries(formId: string): Promise<{ items: FormWebhookDelivery[] }> {
  return apiFetch<{ items: FormWebhookDelivery[] }>(`/api/v1/forms/${formId}/webhook-deliveries`)
}

export function retryWebhookDelivery(deliveryId: string): Promise<FormWebhookDelivery> {
  return postJson<FormWebhookDelivery>(`/api/v1/form-webhooks/${deliveryId}/retry`)
}

export interface FormsAnalyticsData {
  days: number
  total_submissions: number
  submitted_count: number
  total_views: number
  total_starts: number
  conversion_rate_pct: number
  by_status: Record<string, number>
  daily_trends: Array<{ date: string; count: number }>
  utm_sources: Record<string, number>
}

export function getFormsAnalytics(formId?: string, days = 30): Promise<FormsAnalyticsData> {
  const params = new URLSearchParams({ days: String(days) })
  if (formId) params.set('form_id', formId)
  return apiFetch<FormsAnalyticsData>(`/api/v1/forms-analytics?${params.toString()}`)
}

export function moveSubmissionKanban(
  submissionId: string,
  toStatus: string,
  reason?: string,
): Promise<FormSubmission> {
  return postJson<FormSubmission>(`/api/v1/form-submissions/${submissionId}/kanban`, {
    to_status: toStatus,
    reason,
  })
}

export interface FormReportSummary {
  id: string
  form_id: string | null
  name: string
  report_type: string
  schedule_cron: string | null
  recipients: string[]
  last_run_at: string | null
  created_at: string
}

export function listFormReports(): Promise<{ items: FormReportSummary[] }> {
  return apiFetch<{ items: FormReportSummary[] }>('/api/v1/form-reports')
}

export function createFormReport(input: {
  name: string
  report_type?: string
  form_id?: string
  schedule_cron?: string
  recipients?: string[]
}): Promise<FormReportSummary> {
  return postJson<FormReportSummary>('/api/v1/form-reports', input)
}

export function runFormReport(
  reportId: string,
  deliverEmail = false,
): Promise<{
  report_id: string
  name: string
  csv_bytes: number
  delivered_to: string[]
  preview: string
}> {
  return postJson(`/api/v1/form-reports/${reportId}/run`, { deliver_email: deliverEmail })
}

export function assessAndPurgeForms(input: {
  retention_days: number
  dry_run: boolean
  form_id?: string
}): Promise<{
  dry_run: boolean
  retention_days: number
  matched: number
  skipped_legal_hold: number
  purged: number
  eligible_ids: string[]
}> {
  return postJson('/api/v1/forms/retention/assess-purge', input)
}

export function aiGenerateForm(input: {
  prompt: string
  title?: string
  create_draft?: boolean
}): Promise<{
  provider_mode: string
  requires_human_review: boolean
  title: string
  schema: FormSchema
  draft_form?: FormDetail | null
}> {
  return postJson('/api/v1/forms/ai/generate', input)
}

export async function aiExtractDocument(
  file: File,
  createDraft = false,
): Promise<{
  requires_human_review: boolean
  title: string
  schema: FormSchema
  extracted_answers: Record<string, unknown>
  draft_form?: FormDetail | null
}> {
  const body = new FormData()
  body.append('file', file)
  body.append('create_draft', String(createDraft))
  const res = await fetch(`${API_BASE_URL}/api/v1/forms/ai/extract-document`, {
    method: 'POST',
    body,
    credentials: 'include',
    headers: { Authorization: `Bearer ${getAccessToken() ?? ''}` },
  })
  if (!res.ok) throw new ApiError(res.status, 'Document extraction failed')
  return (await res.json()) as {
    requires_human_review: boolean
    title: string
    schema: FormSchema
    extracted_answers: Record<string, unknown>
    draft_form?: FormDetail | null
  }
}

export function createFormOrder(
  formId: string,
  input: {
    line_items: Array<{ sku: string; name: string; quantity: number; unit_amount_minor: number }>
    currency?: string
    provider?: string
    idempotency_key?: string
    submission_id?: string
  },
): Promise<FormPaymentOrder> {
  return postJson<FormPaymentOrder>(`/api/v1/forms/${formId}/orders`, input)
}

export function listFormOrders(formId: string): Promise<{ items: FormPaymentOrder[] }> {
  return apiFetch<{ items: FormPaymentOrder[] }>(`/api/v1/forms/${formId}/orders`)
}

export function checkoutFormOrder(orderId: string, outcome = 'paid'): Promise<FormPaymentOrder> {
  return postJson<FormPaymentOrder>(`/api/v1/form-orders/${orderId}/checkout`, { outcome })
}

export function reconcileFormOrder(orderId: string): Promise<FormPaymentOrder> {
  return postJson<FormPaymentOrder>(`/api/v1/form-orders/${orderId}/reconcile`)
}

export function listApiKeys(): Promise<{ items: PlatformApiKey[] }> {
  return apiFetch<{ items: PlatformApiKey[] }>('/api/v1/integrations/api-keys')
}

export function createApiKey(input: { name: string; scopes: string[] }): Promise<PlatformApiKey> {
  return postJson<PlatformApiKey>('/api/v1/integrations/api-keys', input)
}

export function revokeApiKey(keyId: string): Promise<{ id: string; active: boolean }> {
  return apiFetch<{ id: string; active: boolean }>(`/api/v1/integrations/api-keys/${keyId}`, {
    method: 'DELETE',
  })
}

export function listIntegrationWebhooks(): Promise<{ items: PlatformIntegrationWebhook[] }> {
  return apiFetch<{ items: PlatformIntegrationWebhook[] }>('/api/v1/integrations/webhooks')
}

export function createIntegrationWebhook(input: {
  product?: string
  name: string
  url: string
  events?: string[]
  field_mapping?: Record<string, unknown>
}): Promise<PlatformIntegrationWebhook> {
  return postJson<PlatformIntegrationWebhook>('/api/v1/integrations/webhooks', input)
}

export function getPortalConfig(): Promise<{ portal: FormPortalConfig | null }> {
  return apiFetch<{ portal: FormPortalConfig | null }>('/api/v1/forms-portal')
}

export function upsertPortalConfig(input: {
  portal_slug: string
  brand_name: string
  logo_url?: string | null
  primary_color?: string
  accent_color?: string
  custom_domain?: string | null
  published?: boolean
}): Promise<FormPortalConfig> {
  return apiFetch<FormPortalConfig>('/api/v1/forms-portal', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
}

export function verifyPortalDomain(): Promise<FormPortalConfig> {
  return postJson<FormPortalConfig>('/api/v1/forms-portal/verify-domain')
}

export async function getPublicPortal(portalSlug: string): Promise<{
  portal: {
    portal_slug: string
    brand_name: string
    logo_url: string | null
    primary_color: string
    accent_color: string
    custom_domain: string | null
  }
  forms: Array<{
    id: string
    key: string
    title: string
    description: string | null
    category: string
  }>
}> {
  const res = await fetch(`${API_BASE_URL}/api/v1/public/portal/${encodeURIComponent(portalSlug)}`)
  if (!res.ok) throw new ApiError(res.status, 'Portal not found')
  return res.json()
}
