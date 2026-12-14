import { apiFetch, postJson } from '../../services/api'
import type {
  VaultAccessLogEntry,
  VaultGrant,
  VaultItemKind,
  VaultItemMeta,
  VaultItemStatus,
  VaultRevealResult,
} from './types'

export function listVaultItems(params?: {
  kind?: VaultItemKind
  status?: VaultItemStatus
  rotation_due_only?: boolean
  limit?: number
  offset?: number
}): Promise<{ items: VaultItemMeta[] }> {
  const qs = new URLSearchParams()
  if (params?.kind) qs.set('kind', params.kind)
  if (params?.status) qs.set('status', params.status)
  if (params?.rotation_due_only) qs.set('rotation_due_only', 'true')
  if (params?.limit !== undefined) qs.set('limit', String(params.limit))
  if (params?.offset !== undefined) qs.set('offset', String(params.offset))
  const suffix = qs.toString() ? `?${qs.toString()}` : ''
  return apiFetch<{ items: VaultItemMeta[] }>(`/api/v1/vault/items${suffix}`)
}

export function getVaultItem(itemId: string): Promise<VaultItemMeta> {
  return apiFetch<VaultItemMeta>(`/api/v1/vault/items/${itemId}`)
}

export function createVaultItem(body: {
  kind: VaultItemKind
  name: string
  secret_value: string
  description?: string | null
  tags?: string[]
  rotation_due_on?: string | null
}): Promise<VaultItemMeta> {
  return postJson<VaultItemMeta>('/api/v1/vault/items', body)
}

export function updateVaultItemMetadata(
  itemId: string,
  body: {
    name?: string
    description?: string | null
    tags?: string[]
    rotation_due_on?: string | null
  },
): Promise<VaultItemMeta> {
  return apiFetch<VaultItemMeta>(`/api/v1/vault/items/${itemId}`, {
    method: 'PATCH',
    body: JSON.stringify(body),
  })
}

export function rotateVaultItem(
  itemId: string,
  body: { secret_value: string; rotation_due_on?: string | null },
): Promise<VaultItemMeta> {
  return postJson<VaultItemMeta>(`/api/v1/vault/items/${itemId}/rotate`, body)
}

export function archiveVaultItem(itemId: string, reason?: string): Promise<VaultItemMeta> {
  return postJson<VaultItemMeta>(`/api/v1/vault/items/${itemId}/archive`, reason ? { reason } : {})
}

/** Never cache reveal responses; callers must clear plaintext from component state promptly. */
export function revealVaultItem(
  itemId: string,
  justification: string,
  stepUp?: { totp_code?: string; password?: string },
): Promise<VaultRevealResult> {
  return apiFetch<VaultRevealResult>(`/api/v1/vault/items/${itemId}/reveal`, {
    method: 'POST',
    cache: 'no-store',
    body: JSON.stringify({ justification, ...(stepUp ?? {}) }),
  })
}

export function listVaultGrants(
  itemId: string,
  params?: { limit?: number; offset?: number },
): Promise<{ items: VaultGrant[] }> {
  const qs = new URLSearchParams()
  if (params?.limit !== undefined) qs.set('limit', String(params.limit))
  if (params?.offset !== undefined) qs.set('offset', String(params.offset))
  const suffix = qs.toString() ? `?${qs.toString()}` : ''
  return apiFetch<{ items: VaultGrant[] }>(`/api/v1/vault/items/${itemId}/grants${suffix}`)
}

export function requestVaultAccess(
  itemId: string,
  body: { justification: string; ttl_hours: number },
): Promise<VaultGrant> {
  return postJson<VaultGrant>(`/api/v1/vault/items/${itemId}/access-requests`, body)
}

export function createDirectVaultGrant(
  itemId: string,
  body: { principal_id: string; justification: string; ttl_hours: number },
): Promise<VaultGrant> {
  return postJson<VaultGrant>(`/api/v1/vault/items/${itemId}/grants`, body)
}

export function approveVaultGrant(grantId: string, reason?: string): Promise<VaultGrant> {
  return postJson<VaultGrant>(`/api/v1/vault/grants/${grantId}/approve`, reason ? { reason } : {})
}

export function denyVaultGrant(grantId: string, reason: string): Promise<VaultGrant> {
  return postJson<VaultGrant>(`/api/v1/vault/grants/${grantId}/deny`, { reason })
}

export function revokeVaultGrant(grantId: string, reason?: string): Promise<VaultGrant> {
  return postJson<VaultGrant>(`/api/v1/vault/grants/${grantId}/revoke`, reason ? { reason } : {})
}

export function expireVaultGrant(grantId: string): Promise<VaultGrant> {
  return postJson<VaultGrant>(`/api/v1/vault/grants/${grantId}/expire`, {})
}

export function listVaultAccessLog(
  itemId: string,
  params?: { limit?: number; offset?: number },
): Promise<{ items: VaultAccessLogEntry[] }> {
  const qs = new URLSearchParams()
  if (params?.limit !== undefined) qs.set('limit', String(params.limit))
  if (params?.offset !== undefined) qs.set('offset', String(params.offset))
  const suffix = qs.toString() ? `?${qs.toString()}` : ''
  return apiFetch<{ items: VaultAccessLogEntry[] }>(
    `/api/v1/vault/items/${itemId}/access-log${suffix}`,
  )
}

export function assignVaultRevealer(
  tenantId: string,
  membershipId: string,
  justification: string,
): Promise<{ assigned: boolean }> {
  return postJson<{ assigned: boolean }>(
    `/api/v1/platform/tenants/${tenantId}/members/${membershipId}/vault-revealer`,
    { justification },
  )
}

export function revokeVaultRevealer(
  tenantId: string,
  membershipId: string,
  reason: string,
): Promise<{ removed: boolean }> {
  const qs = new URLSearchParams({ reason })
  return apiFetch<{ removed: boolean }>(
    `/api/v1/platform/tenants/${tenantId}/members/${membershipId}/vault-revealer?${qs.toString()}`,
    { method: 'DELETE' },
  )
}

export interface MfaStatus {
  totp_enabled: boolean
  totp_verified: boolean
  recovery_codes_remaining: number
  step_up_valid: boolean
  webauthn_credentials: Array<{
    id: string
    credential_id: string
    label: string
    alg: string
    sign_count: number
    transports: string[]
    created_at: string
    last_used_at: string | null
  }>
}

export interface AuthSessionItem {
  id: string
  tenant_id: string
  auth_method: string
  is_current: boolean
  created_at: string
  last_used_at: string
  idle_expires_at: string
  revoked_at: string | null
  revoked_reason: string | null
}

export function getMfaStatus(): Promise<MfaStatus> {
  return apiFetch<MfaStatus>('/api/v1/auth/mfa/status')
}

export function enrollTotp(): Promise<{ secret: string; otpauth_uri: string; qr_svg: string }> {
  return postJson('/api/v1/auth/mfa/totp/enroll', {})
}

export function verifyTotp(
  code: string,
): Promise<{ totp_enabled: boolean; recovery_codes: string[] }> {
  return postJson('/api/v1/auth/mfa/totp/verify', { code })
}

export function disableTotp(body: {
  code?: string
  password?: string
}): Promise<{ totp_enabled: boolean }> {
  return apiFetch('/api/v1/auth/mfa/totp', {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}

export function deleteWebauthnCredential(credId: string): Promise<{ deleted: boolean }> {
  return apiFetch(`/api/v1/auth/webauthn/credentials/${credId}`, { method: 'DELETE' })
}

export function performStepUp(body: {
  password?: string
  totp_code?: string
  recovery_code?: string
}): Promise<{ step_up_valid: boolean; verified_at: string; expires_at: string }> {
  return postJson('/api/v1/auth/step-up', body)
}

export function listSessions(): Promise<{ items: AuthSessionItem[] }> {
  return apiFetch('/api/v1/auth/sessions')
}

export function revokeSession(sessionId: string): Promise<{ id: string; revoked: boolean }> {
  return apiFetch(`/api/v1/auth/sessions/${sessionId}`, { method: 'DELETE' })
}

export function revokeOtherSessions(): Promise<{ revoked_count: number }> {
  return postJson('/api/v1/auth/sessions/revoke-others', {})
}

// ── Slice 2: Credential Management ───────────────────────────────────────────

export type VaultGeneratedPassword = {
  password: string
  score: number
  label: string
  is_weak: boolean
  recommendations: string[]
}

export type VaultPasswordAssessment = {
  score: number
  label: string
  is_weak: boolean
  recommendations: string[]
  breached: boolean
  source: string
}

export type VaultPasswordPolicy = {
  id: string
  name: string
  min_length: number
  require_upper: boolean
  require_lower: boolean
  require_digit: boolean
  require_symbol: boolean
  max_age_days: number | null
  disallow_reuse: boolean
  is_default: boolean
  created_at: string
}

export type VaultHealthFinding = {
  item_id: string
  name: string
  kind: string
  issues: string[]
  strength_score: number | null
  rotation_due_at: string | null
  updated_at: string
}

export type VaultHealthReport = {
  total_active: number
  health_score: number
  weak_count: number
  reused_count: number
  breached_count: number
  rotation_due_count: number
  old_unchanged_count: number
  findings: VaultHealthFinding[]
  recommendations: string[]
}

export type VaultItemVersion = {
  id: string
  item_id: string
  version_no: number
  key_ref: string
  strength_score: number | null
  created_by: string
  created_at: string
}

export type VaultAutoRotateResult = {
  job_id: string
  status: string
  item?: Record<string, unknown> | null
  error?: string | null
}

export function generateVaultPassword(body: {
  length?: number
  include_upper?: boolean
  include_lower?: boolean
  include_digits?: boolean
  include_symbols?: boolean
  exclude_ambiguous?: boolean
}): Promise<VaultGeneratedPassword> {
  return postJson('/api/v1/vault/generate-password', body)
}

export function assessVaultPassword(body: {
  secret_value: string
  allow_external_hibp?: boolean
}): Promise<VaultPasswordAssessment> {
  return postJson('/api/v1/vault/assess-password', body)
}

export function listVaultPolicies(): Promise<{ items: VaultPasswordPolicy[] }> {
  return apiFetch('/api/v1/vault/policies')
}

export function createVaultPolicy(body: {
  name: string
  min_length?: number
  require_upper?: boolean
  require_lower?: boolean
  require_digit?: boolean
  require_symbol?: boolean
  max_age_days?: number | null
  disallow_reuse?: boolean
  is_default?: boolean
}): Promise<VaultPasswordPolicy> {
  return postJson('/api/v1/vault/policies', body)
}

export function getVaultHealth(): Promise<VaultHealthReport> {
  return apiFetch('/api/v1/vault/health')
}

export function sendVaultReminders(): Promise<{ reminded_count: number }> {
  return postJson('/api/v1/vault/reminders', {})
}

export function listVaultItemVersions(itemId: string): Promise<{ items: VaultItemVersion[] }> {
  return apiFetch(`/api/v1/vault/items/${itemId}/versions`)
}

export function restoreVaultItemVersion(
  itemId: string,
  versionNo: number,
): Promise<Record<string, unknown>> {
  return postJson(`/api/v1/vault/items/${itemId}/versions/${versionNo}/restore`, {})
}

export function autoRotateVaultItem(
  itemId: string,
  body: { adapter: string; target_ref?: string },
): Promise<VaultAutoRotateResult> {
  return postJson(`/api/v1/vault/items/${itemId}/auto-rotate`, body)
}
