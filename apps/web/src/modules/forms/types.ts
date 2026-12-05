export type FormAudience = 'internal' | 'external' | 'both'
export type FormStatus = 'draft' | 'published' | 'archived'

export type FieldType =
  'text' | 'textarea' | 'number' | 'date' | 'boolean' | 'select' | 'multiselect' | 'email' | 'file'

export type ConditionOp = 'eq' | 'neq' | 'in' | 'not_in' | 'contains' | 'is_set' | 'is_empty'

export type ConditionValue = string | number | boolean | string[]

export interface ConditionLeaf {
  field: string
  op: ConditionOp
  value?: ConditionValue
}

export type ConditionNode = ConditionLeaf | { all: ConditionNode[] } | { any: ConditionNode[] }

export interface FieldConstraints {
  min_length?: number | null
  max_length?: number | null
  pattern?: string | null
  min_value?: number | null
  max_value?: number | null
  options?: string[]
}

export interface FormField {
  key: string
  label: string
  type: FieldType
  required?: boolean
  help_text?: string | null
  constraints?: FieldConstraints
  visible_when?: ConditionNode | null
  required_when?: ConditionNode | null
}

export interface FormSection {
  key: string
  title: string
  fields: FormField[]
}

export interface FormSchema {
  sections: FormSection[]
}

export interface FormVersion {
  id: string
  form_id: string
  version_no: number
  schema: FormSchema
  immutable: boolean
  published_by: string | null
  published_at: string | null
  created_at: string
}

export interface FormSummary {
  id: string
  key: string
  title: string
  description: string | null
  category: string
  audience: FormAudience
  is_template: boolean
  status: FormStatus
  current_version_no: number
  current_version_id: string | null
  created_at: string
  updated_at: string
}

export interface FormDetail extends FormSummary {
  versions: FormVersion[]
}

export interface FormPublishResult extends FormSummary {
  published_version: FormVersion
}

export interface FormListFilters {
  status?: FormStatus
  category?: string
  is_template?: boolean
}

export interface FormCreateInput {
  key: string
  title: string
  description?: string | null
  category?: string
  audience?: FormAudience
  is_template?: boolean
  schema: FormSchema
}

export interface FormUpdateInput {
  title?: string
  description?: string | null
  category?: string
  audience?: FormAudience
}

export interface FormCloneInput {
  key: string
  title: string
  audience?: FormAudience
}

export type SubmissionStatus =
  'draft' | 'submitted' | 'returned_for_changes' | 'accepted' | 'rejected'

export type ReviewDecision = 'accepted' | 'rejected' | 'returned_for_changes'

export type AttachmentStatus = 'quarantined' | 'released' | 'rejected'

export interface FormSubmission {
  id: string
  tenant_id: string
  form_id: string
  form_version_id: string
  submitter_id: string
  vendor_id: string | null
  status: SubmissionStatus
  answers: Record<string, unknown>
  submitted_at: string | null
  decided_by: string | null
  decided_at: string | null
  created_at: string
  updated_at: string
}

export interface SubmissionHistoryItem {
  id: string
  submission_id: string
  from_status: SubmissionStatus | null
  to_status: SubmissionStatus
  actor_id: string
  actor_kind: string
  reason: string | null
  created_at: string
}

export interface FormSubmissionDetail extends FormSubmission {
  history: SubmissionHistoryItem[]
}

export interface FormAttachment {
  id: string
  submission_id: string
  field_key: string
  filename: string
  content_type: string
  size_bytes: number
  sha256: string
  status: AttachmentStatus
  scan_result: string | null
  uploaded_by: string
  created_at: string
}

export interface SubmissionListFilters {
  form_id?: string
  status?: SubmissionStatus
  vendor_id?: string
}
