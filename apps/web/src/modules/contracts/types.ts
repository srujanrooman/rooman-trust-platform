export interface EligibleVendor {
  vendor_id: string
  vendor_status: string
  updated_at: string
}

export interface ContractTemplate {
  id: string
  name: string
  contract_type: string
  description: string | null
  body_template: string
  status: string
  version_no: number
  approved_at: string | null
  created_at: string
}

export interface ClauseLibraryItem {
  id: string
  key: string
  title: string
  category: string
  body: string
  status: string
  version_no: number
  created_at: string
}

export interface ContractSummary {
  id: string
  vendor_id: string
  title: string
  contract_type: string
  relationship_kind: string
  parent_contract_id: string | null
  status: string
  value_amount: string | null
  value_currency: string | null
  start_on: string | null
  end_on: string | null
  renewal_on: string | null
  notice_days: number | null
  current_version_id: string | null
  current_version_no: number
  vendor_status_flag?: string
  status_reason?: string | null
  created_at: string
}

export interface ContractVersion {
  id: string
  contract_id: string
  version_no: number
  body_text: string
  summary: string | null
  document_id: string | null
  document_filename: string | null
  document_status: string
  scan_result: string | null
  analysis_status: string
  frozen: boolean
  created_by: string
  created_at: string
}

export interface ContractClause {
  id: string
  clause_type: string
  title: string
  body: string
  source: string
  status: string
  created_at: string
}

export interface ContractApproval {
  id: string
  stage_no: number
  stage_name: string
  required_role: string
  status: string
  approver_id: string | null
  comment: string | null
  decided_at: string | null
}

export interface SignatureRequestView {
  id: string
  provider: string
  provider_envelope_id: string
  status: string
  signers: {
    name: string
    email: string
    role: string
    status: string
    signed_at: string | null
  }[]
  has_evidence: boolean
  evidence_sha256: string | null
  initiated_at: string
  completed_at: string | null
}

export interface ContractDetail extends ContractSummary {
  parties: {
    id: string
    party_kind: string
    name: string
    email: string | null
    role_label: string | null
  }[]
  signature_requests: SignatureRequestView[]
  current_version?: ContractVersion | null
  versions?: ContractVersion[]
  clauses?: ContractClause[]
  approvals?: ContractApproval[]
  amendments_and_renewals?: {
    id: string
    title: string
    kind: string
    status: string
  }[]
}

export interface ContractComment {
  id: string
  contract_version_id: string
  author_id: string
  body: string
  resolved: boolean
  resolved_at: string | null
  created_at: string
}

export interface ContractObligation {
  id: string
  contract_id: string
  title: string
  description: string | null
  owner_id: string
  due_on: string
  recurrence: string
  status: string
  evidence_note: string | null
  completed_at: string | null
  reminder_sent_at: string | null
}

export interface ContractSuggestion {
  id: string
  contract_version_id: string
  kind: string
  clause_type: string | null
  value: string | null
  severity: string
  confidence: number
  evidence: string | null
  method: string
  status: string
}

export interface ContractDashboard {
  by_status: Record<string, number>
  awaiting_approval: number
  out_for_signature: number
  expiring_within_30_days: number
  flagged_vendor_contracts: number
  open_obligations: number
  overdue_obligations: number
}

export interface VersionCompare {
  contract_id: string
  from_version: number
  to_version: number
  added_lines: number
  removed_lines: number
  diff: string[]
}

export interface ContractNegotiationRound {
  id: string
  contract_id: string
  round_no: number
  title: string
  status: string
  initiated_by: string
  initiated_by_label: string | null
  summary: string | null
  closed_at: string | null
  closed_by: string | null
  created_at: string
  updated_at: string
}
