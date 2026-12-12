import { apiFetch, postJson } from '../../services/api'

export type ScimTokenItem = {
  id: string
  name: string
  token_prefix: string
  scopes: string[]
  created_by: string
  expires_at: string | null
  last_used_at: string | null
  revoked_at: string | null
  created_at: string
  token?: string
}

export type ProvisionedUserItem = {
  id: string
  external_id: string
  user_name: string
  display_name: string
  active: boolean
  membership_status: string
  updated_at: string
}

export type DirectoryConnectionItem = {
  id: string
  name: string
  provider_type: string
  host: string
  port: number
  use_tls: boolean
  verify_tls_cert: boolean
  has_ca_cert: boolean
  bind_dn: string
  base_dn: string
  user_filter: string
  group_filter: string
  group_role_mapping: Record<string, string[]>
  conflict_resolution: string
  sync_interval_minutes: number | null
  enabled: boolean
  last_sync_at: string | null
  last_sync_status: string | null
  key_ref: string
  created_at: string
  updated_at: string
}

export type DirectorySyncRunItem = {
  id: string
  connection_id: string
  trigger_mode: string
  status: string
  users_created: number
  users_updated: number
  users_suspended: number
  groups_synced: number
  conflicts_resolved: number
  error_message: string | null
  started_at: string
  completed_at: string | null
}

export type VaultGroupMemberItem = {
  membership_id: string
  user_id: string
  email: string
  display_name: string
  status: string
}

export type VaultGroupShareItem = {
  item_id: string
  item_name: string
  item_kind: string
  access_level: string
}

export type VaultGroupItem = {
  id: string
  name: string
  description: string | null
  external_id: string | null
  source: string
  role_keys: string[]
  policy: Record<string, unknown>
  members: VaultGroupMemberItem[]
  shares: VaultGroupShareItem[]
  created_at: string
  updated_at: string
}

export function listScimTokens(): Promise<{ items: ScimTokenItem[] }> {
  return apiFetch('/api/v1/enterprise-identity/scim-tokens')
}

export function createScimToken(body: {
  name: string
  scopes?: string[]
  expires_in_days?: number | null
}): Promise<ScimTokenItem> {
  return postJson('/api/v1/enterprise-identity/scim-tokens', body)
}

export function rotateScimToken(tokenId: string): Promise<ScimTokenItem> {
  return postJson(`/api/v1/enterprise-identity/scim-tokens/${tokenId}/rotate`, {})
}

export function revokeScimToken(tokenId: string): Promise<{ id: string; revoked: boolean }> {
  return apiFetch(`/api/v1/enterprise-identity/scim-tokens/${tokenId}`, { method: 'DELETE' })
}

export function listProvisionedUsers(): Promise<{ items: ProvisionedUserItem[] }> {
  return apiFetch('/api/v1/enterprise-identity/provisioned-users')
}

export function listDirectoryConnections(): Promise<{ items: DirectoryConnectionItem[] }> {
  return apiFetch('/api/v1/enterprise-identity/directories')
}

export function createDirectoryConnection(body: {
  name: string
  provider_type: string
  host: string
  port?: number
  use_tls?: boolean
  verify_tls_cert?: boolean
  ca_cert_pem?: string | null
  bind_dn: string
  bind_password: string
  base_dn: string
  conflict_resolution?: string
  sync_interval_minutes?: number | null
  group_role_mapping?: Record<string, string[]>
}): Promise<DirectoryConnectionItem> {
  return postJson('/api/v1/enterprise-identity/directories', body)
}

export function deleteDirectoryConnection(connectionId: string): Promise<{ deleted: boolean }> {
  return apiFetch(`/api/v1/enterprise-identity/directories/${connectionId}`, {
    method: 'DELETE',
  })
}

export function syncDirectoryConnection(
  connectionId: string,
  suspendMissing = false,
): Promise<DirectorySyncRunItem> {
  return postJson(`/api/v1/enterprise-identity/directories/${connectionId}/sync`, {
    suspend_missing: suspendMissing,
  })
}

export function listDirectorySyncRuns(
  connectionId: string,
): Promise<{ items: DirectorySyncRunItem[] }> {
  return apiFetch(`/api/v1/enterprise-identity/directories/${connectionId}/runs`)
}

export function listVaultGroups(): Promise<{ items: VaultGroupItem[] }> {
  return apiFetch('/api/v1/enterprise-identity/groups')
}

export function createVaultGroup(body: {
  name: string
  description?: string | null
  role_keys?: string[]
  policy?: Record<string, unknown>
}): Promise<VaultGroupItem> {
  return postJson('/api/v1/enterprise-identity/groups', body)
}

export function deleteVaultGroup(groupId: string): Promise<{ deleted: boolean }> {
  return apiFetch(`/api/v1/enterprise-identity/groups/${groupId}`, { method: 'DELETE' })
}

export function addVaultGroupMember(
  groupId: string,
  membershipId: string,
): Promise<VaultGroupItem> {
  return postJson(`/api/v1/enterprise-identity/groups/${groupId}/members`, {
    membership_id: membershipId,
  })
}

export function removeVaultGroupMember(
  groupId: string,
  membershipId: string,
): Promise<VaultGroupItem> {
  return apiFetch(`/api/v1/enterprise-identity/groups/${groupId}/members/${membershipId}`, {
    method: 'DELETE',
  })
}

export function shareItemWithVaultGroup(
  groupId: string,
  itemId: string,
  accessLevel: 'read_meta' | 'request_access' = 'read_meta',
): Promise<VaultGroupItem> {
  return postJson(`/api/v1/enterprise-identity/groups/${groupId}/shares`, {
    item_id: itemId,
    access_level: accessLevel,
  })
}
