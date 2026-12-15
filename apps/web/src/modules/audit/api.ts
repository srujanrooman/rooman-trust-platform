/** Audit event API client. */

import { apiFetch } from '../../services/api'

export interface AuditEvent {
  id: string
  occurred_at: string
  actor_id: string | null
  action: string
  resource_kind: string
  resource_id: string | null
  outcome: string
  metadata: Record<string, unknown> | null
}

export interface AuditListParams {
  limit?: number
  action?: string
}

export async function listAuditEvents(
  params: AuditListParams = {},
): Promise<{ items: AuditEvent[] }> {
  const qs = new URLSearchParams()
  if (params.limit !== undefined) qs.set('limit', String(params.limit))
  if (params.action) qs.set('action', params.action)
  const path = `/api/v1/audit-events${qs.toString() ? `?${qs.toString()}` : ''}`
  return apiFetch<{ items: AuditEvent[] }>(path)
}

export function exportAuditEventsToCsv(events: AuditEvent[], filename = 'audit-events.csv'): void {
  const headers = [
    'id',
    'occurred_at',
    'actor_id',
    'action',
    'resource_kind',
    'resource_id',
    'outcome',
  ]
  const rows = events.map((e) => [
    e.id,
    e.occurred_at,
    e.actor_id ?? '',
    e.action,
    e.resource_kind,
    e.resource_id ?? '',
    e.outcome,
  ])
  const csv = [headers, ...rows]
    .map((r) => r.map((v) => `"${String(v).replace(/"/g, '""')}"`).join(','))
    .join('\n')
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
}

export function exportAuditEventsToJson(
  events: AuditEvent[],
  filename = 'audit-events.json',
): void {
  const json = JSON.stringify(events, null, 2)
  const blob = new Blob([json], { type: 'application/json;charset=utf-8;' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
}
