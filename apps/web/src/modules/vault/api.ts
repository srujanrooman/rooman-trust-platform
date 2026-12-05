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
export function revealVaultItem(itemId: string, justification: string): Promise<VaultRevealResult> {
  return apiFetch<VaultRevealResult>(`/api/v1/vault/items/${itemId}/reveal`, {
    method: 'POST',
    cache: 'no-store',
    body: JSON.stringify({ justification }),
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
