/** Notification Center API client. */

import { apiFetch, ApiError } from '../../services/api'

export interface Notification {
  id: string
  tenant_id: string
  user_id: string
  title: string
  body: string
  kind: string
  status: string
  action_url: string | null
  action_label: string | null
  source_module: string | null
  source_event_id: string | null
  read_at: string | null
  read_by: string | null
  expires_at: string | null
  created_at: string
  updated_at: string
  is_read: boolean
}

export interface NotificationListParams {
  status?: string
  kind?: string
  limit?: number
  offset?: number
  include_read?: boolean
}

export interface NotificationListResponse {
  items: Notification[]
  limit: number
  offset: number
}

export interface UnreadCountResponse {
  unread_count: number
}

export interface Preference {
  id: string
  tenant_id: string
  user_id: string
  kind: string
  enabled: boolean
  email_enabled: boolean
  in_app_enabled: boolean
  created_at: string
  updated_at: string
}

export interface PreferenceUpdate {
  enabled?: boolean
  email_enabled?: boolean
  in_app_enabled?: boolean
}

export async function listNotifications(params: NotificationListParams = {}): Promise<NotificationListResponse> {
  const qs = new URLSearchParams()
  if (params.status) qs.set('status', params.status)
  if (params.kind) qs.set('kind', params.kind)
  if (params.limit !== undefined) qs.set('limit', String(params.limit))
  if (params.offset !== undefined) qs.set('offset', String(params.offset))
  if (params.include_read !== undefined) qs.set('include_read', String(params.include_read))
  const path = `/api/v1/notifications${qs.toString() ? `?${qs.toString()}` : ''}`
  return apiFetch<NotificationListResponse>(path)
}

export async function getUnreadCount(): Promise<UnreadCountResponse> {
  return apiFetch<UnreadCountResponse>('/api/v1/notifications/unread-count')
}

export async function markRead(notificationId: string): Promise<Notification> {
  return apiFetch<Notification>(`/api/v1/notifications/${notificationId}/read`, {
    method: 'PATCH',
  })
}

export async function markAllRead(): Promise<{ marked_read: number }> {
  return apiFetch<{ marked_read: number }>('/api/v1/notifications/read-all', {
    method: 'POST',
  })

}

export async function deleteNotification(notificationId: string): Promise<{ deleted: boolean }> {
  return apiFetch<{ deleted: boolean }>(`/api/v1/notifications/${notificationId}`, {
    method: 'DELETE',
  })
}

export async function listPreferences(): Promise<Preference[]> {
  return apiFetch<Preference[]>('/api/v1/notifications/preferences')
}

export async function updatePreference(kind: string, body: PreferenceUpdate): Promise<Preference> {
  return apiFetch<Preference>(`/api/v1/notifications/preferences/${kind}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}
