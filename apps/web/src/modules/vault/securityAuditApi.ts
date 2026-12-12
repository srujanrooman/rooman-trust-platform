import { apiFetch, postJson } from '../../services/api'

export type SecurityEventItem = {
  id: string
  occurred_at: string
  actor_id: string | null
  actor_kind: string
  category: string
  action: string
  severity: string
  resource_kind: string
  resource_id: string | null
  outcome: string
  ip_address: string | null
  correlation_id: string
  metadata: Record<string, unknown>
  prev_hash: string | null
  event_hash: string
}

export type SecurityDashboardData = {
  summary: {
    total_events_7d: number
    critical_high_count: number
    failed_auth_7d: number
    policy_violations_7d: number
    rotation_failures: number
    weak_or_breached_items: number
  }
  audit_trends: Array<{ date: string; total: number; failed_auth: number }>
  critical_high_alerts: SecurityEventItem[]
  recent_events: SecurityEventItem[]
  directory_health: {
    connections: number
    healthy: number
    failed: number
  }
  notifications: { sent: number; failed: number }
  siem: { active_subscriptions: number; delivered: number; failed: number }
}

export type AuditExportItem = {
  id: string
  format: string
  filters: Record<string, unknown>
  status: string
  row_count: number
  schedule_cron: string | null
  created_at: string
  completed_at: string | null
}

export type AlertPreferenceItem = {
  id: string
  alert_type: string
  enabled: boolean
  min_severity: string
  recipients: string[]
  dedup_window_minutes: number
  updated_at: string
}

export type NotificationDeliveryItem = {
  id: string
  event_id: string
  alert_type: string
  recipient: string
  status: string
  attempts: number
  last_error: string | null
  sent_at: string | null
  created_at: string
}

export type SiemSubscriptionItem = {
  id: string
  name: string
  url: string
  format: string
  event_categories: string[]
  min_severity: string
  retention_days: number
  active: boolean
  created_at: string
  secret_hmac?: string
}

export type SiemDeliveryItem = {
  id: string
  subscription_id: string
  event_id: string
  idempotency_key: string
  status: string
  attempts: number
  last_status_code: number | null
  last_error: string | null
  delivered_at: string | null
  created_at: string
}

export function getSecurityDashboard(): Promise<SecurityDashboardData> {
  return apiFetch('/api/v1/security-audit/dashboard')
}

export function listSecurityEvents(params: {
  category?: string
  severity?: string
  outcome?: string
  limit?: number
  offset?: number
}): Promise<{ total: number; items: SecurityEventItem[] }> {
  const sp = new URLSearchParams()
  if (params.category) sp.set('category', params.category)
  if (params.severity) sp.set('severity', params.severity)
  if (params.outcome) sp.set('outcome', params.outcome)
  if (params.limit != null) sp.set('limit', String(params.limit))
  if (params.offset != null) sp.set('offset', String(params.offset))
  const qs = sp.toString()
  return apiFetch(`/api/v1/security-audit/events${qs ? `?${qs}` : ''}`)
}

export function verifySecurityChain(): Promise<{
  valid: boolean
  checked: number
  broken_event_id?: string
}> {
  return apiFetch('/api/v1/security-audit/events/verify-chain')
}

export function createAuditExport(body: {
  format: 'csv' | 'pdf' | 'json' | 'cef'
  category?: string | null
  severity?: string | null
  schedule_cron?: string | null
}): Promise<AuditExportItem> {
  return postJson('/api/v1/security-audit/exports', body)
}

export function listAuditExports(): Promise<{ items: AuditExportItem[] }> {
  return apiFetch('/api/v1/security-audit/exports')
}

export function listAlertPreferences(): Promise<{ items: AlertPreferenceItem[] }> {
  return apiFetch('/api/v1/security-audit/alerts/preferences')
}

export function upsertAlertPreference(body: {
  alert_type: string
  enabled: boolean
  min_severity: string
  recipients: string[]
  dedup_window_minutes: number
}): Promise<AlertPreferenceItem> {
  return apiFetch('/api/v1/security-audit/alerts/preferences', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}

export function listAlertDeliveries(): Promise<{ items: NotificationDeliveryItem[] }> {
  return apiFetch('/api/v1/security-audit/alerts/deliveries')
}

export function retryAlertDeliveries(): Promise<{ retried: number; succeeded: number }> {
  return postJson('/api/v1/security-audit/alerts/deliveries/retry', {})
}

export function createSiemSubscription(body: {
  name: string
  url: string
  format: 'json' | 'cef'
  event_categories?: string[]
  min_severity?: string
  retention_days?: number
}): Promise<SiemSubscriptionItem> {
  return postJson('/api/v1/security-audit/siem/subscriptions', body)
}

export function listSiemSubscriptions(): Promise<{ items: SiemSubscriptionItem[] }> {
  return apiFetch('/api/v1/security-audit/siem/subscriptions')
}

export function deleteSiemSubscription(subId: string): Promise<{ deleted: boolean }> {
  return apiFetch(`/api/v1/security-audit/siem/subscriptions/${subId}`, { method: 'DELETE' })
}

export function listSiemDeliveries(): Promise<{ items: SiemDeliveryItem[] }> {
  return apiFetch('/api/v1/security-audit/siem/deliveries')
}

export function retrySiemDeliveries(): Promise<{ retried: number; delivered: number }> {
  return postJson('/api/v1/security-audit/siem/deliveries/retry', {})
}
