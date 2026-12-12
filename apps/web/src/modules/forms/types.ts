export type FormAudience = 'internal' | 'external' | 'both'
export type FormStatus = 'draft' | 'published' | 'archived'

export type FieldType =
  | 'text'
  | 'textarea'
  | 'number'
  | 'date'
  | 'time'
  | 'datetime'
  | 'boolean'
  | 'select'
  | 'radio'
  | 'multiselect'
  | 'email'
  | 'phone'
  | 'url'
  | 'address'
  | 'rating'
  | 'signature'
  | 'file'
  | 'heading'
  | 'divider'
  | 'page_break'
  | 'formula'
  | 'office_use'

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
  max_rating?: number | null
  options?: string[]
}

export interface FormField {
  key: string
  label: string
  type: FieldType
  required?: boolean
  sensitive?: boolean
  help_text?: string | null
  placeholder?: string | null
  alias?: string | null
  default_value?: unknown
  custom_error?: string | null
  formula_expr?: string | null
  constraints?: FieldConstraints
  visible_when?: ConditionNode | null
  required_when?: ConditionNode | null
}

export interface FormSection {
  key: string
  title: string
  page_no?: number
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
  public_enabled?: boolean
  embed_enabled?: boolean
  settings?: Record<string, unknown>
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
  settings?: Record<string, unknown>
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
  submitter_id: string | null
  vendor_id: string | null
  is_anonymous?: boolean
  respondent_email?: string | null
  assigned_to?: string | null
  current_stage_no?: number | null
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

export interface FormApprovalStage {
  id: string
  stage_no: number
  stage_name: string
  required_role: string
  delegated_to_user_id: string | null
  status: 'pending' | 'approved' | 'rejected' | 'returned'
  decided_by: string | null
  decided_at: string | null
  comment: string | null
}

export interface FormSubmissionDetail extends FormSubmission {
  history: SubmissionHistoryItem[]
  approval_stages?: FormApprovalStage[]
}

export interface PublicLinkResult {
  form_id: string
  public_token: string
  public_url: string
  embed_enabled: boolean
  iframe_html: string
  button_html: string
  qr_svg: string
}

export interface FormI18nTranslation {
  title?: string
  description?: string
  submit_label?: string
  fields?: Record<string, { label?: string; help_text?: string }>
}

export interface FormI18nConfig {
  default_language?: string
  supported_languages?: string[]
  rtl_languages?: string[]
  translations?: Record<string, FormI18nTranslation>
}

export interface FormTimerConfig {
  enabled?: boolean
  time_limit_minutes?: number
  auto_submit_on_expiry?: boolean
}

export interface QuizResultSummary {
  id?: string
  attempt_no?: number
  score?: number
  max_score?: number
  percentage?: number
  passed?: boolean
  recorded?: boolean
  submitted_at?: string
}

export interface PublicFormView {
  form_id: string
  title: string
  description: string | null
  version_id: string
  version_no: number
  schema: FormSchema
  embed_enabled: boolean
  welcome_page?: string | null
  thank_you_message: string
  redirect_url?: string | null
  i18n?: FormI18nConfig | null
  timer?: FormTimerConfig | null
  quiz?: { enabled: boolean; show_results_to_respondent: boolean } | null
  prefill?: Record<string, unknown>
  server_now?: string
}

export interface FormPaymentOrder {
  id: string
  tenant_id: string
  form_id: string
  submission_id: string | null
  order_number: string
  provider: string
  simulated: boolean
  currency: string
  amount_minor: number
  line_items: Array<{
    sku: string
    name: string
    quantity: number
    unit_amount_minor: number
    line_total_minor: number
  }>
  status: string
  receipt_number: string | null
  receipt_data: Record<string, unknown>
  paid_at: string | null
  created_at: string
}

export interface PlatformApiKey {
  id: string
  name: string
  key_prefix: string
  api_key?: string
  scopes: string[]
  active: boolean
  expires_at: string | null
  last_used_at: string | null
  revoked_at: string | null
  created_at: string
}

export interface PlatformIntegrationWebhook {
  id: string
  product: string
  name: string
  url: string
  events: string[]
  field_mapping: Record<string, unknown>
  active: boolean
  secret_hmac?: string
  created_at: string
}

export interface FormPortalConfig {
  id: string
  tenant_id: string
  portal_slug: string
  brand_name: string
  logo_url: string | null
  primary_color: string
  accent_color: string
  custom_domain: string | null
  verification_token: string
  verification_record_name: string | null
  verification_record_value: string
  dns_verified: boolean
  tls_status: 'not_configured' | 'pending_dns' | 'dns_verified_tls_pending' | 'active'
  verified_at: string | null
  published: boolean
  updated_at: string
}

export interface FormSubmissionComment {
  id: string
  submission_id: string
  author_id: string
  body: string
  is_internal: boolean
  created_at: string
}

export interface FormWebhook {
  id: string
  form_id: string
  url: string
  events: string[]
  active: boolean
  secret_hmac?: string
  created_at: string
}

export interface FormWebhookDelivery {
  id: string
  webhook_id: string
  submission_id: string | null
  event_type: string
  status: 'pending' | 'delivered' | 'failed'
  attempts: number
  last_status_code: number | null
  last_error: string | null
  delivered_at: string | null
  created_at: string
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
  assigned_to?: string
  q?: string
  sort_by?: 'created_at' | 'submitted_at' | 'status'
  sort_dir?: 'asc' | 'desc'
}
