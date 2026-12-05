export type VaultItemKind = 'credential' | 'api_key' | 'certificate' | 'secret_note'
export type VaultItemStatus = 'active' | 'archived'
export type VaultGrantStatus = 'requested' | 'active' | 'denied' | 'revoked' | 'expired'

export interface VaultItemMeta {
  id: string
  kind: VaultItemKind
  name: string
  description: string | null
  tags: string[]
  key_ref: string
  enc_version: number
  rotation_due_on: string | null
  last_rotated_at: string
  status: VaultItemStatus
  created_by: string
  created_at: string
  updated_at: string
}

export interface VaultRevealResult {
  id: string
  name: string
  kind: VaultItemKind
  secret: string
  grant_expires_at: string
}

export interface VaultGrant {
  id: string
  item_id: string
  principal_id: string
  grant_level: string
  status: VaultGrantStatus
  justification: string
  decision_reason: string | null
  requested_by: string
  decided_by: string | null
  decided_at: string | null
  expires_at: string
  revoked_by: string | null
  revoked_at: string | null
  created_at: string
}

export interface VaultAccessLogEntry {
  id: string
  item_id: string
  actor_id: string
  action: string
  justification: string | null
  occurred_at: string
}
