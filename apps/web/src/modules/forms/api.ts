import { API_BASE_URL, ApiError, apiFetch, getAccessToken, postJson } from '../../services/api'
import type {
  FormAttachment,
  FormCloneInput,
  FormCreateInput,
  FormDetail,
  FormListFilters,
  FormPublishResult,
  FormSchema,
  FormSubmission,
  FormSubmissionDetail,
  FormSummary,
  FormUpdateInput,
  FormVersion,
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
