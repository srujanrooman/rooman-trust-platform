/** Audit event listing page with CSV/JSON export. */

import { useQuery, useState } from 'react'
import { Link } from 'react-router-dom'
import { apiFetch, ApiError } from '../../services/api'
import { useAuth } from '../../services/auth'
import { Alert, Badge, Button, Card, IconAudit, StatCard, Table, Td, Th, TableContainer } from '../../shared/theme'
import { exportAuditEventsToCsv, exportAuditEventsToJson, listAuditEvents, type AuditEvent } from './api'

const PAGE_LIMIT = 50

export function AuditPage() {
  const { can } = useAuth()
  const canRead = can('audit.read')

  const [actionFilter, setActionFilter] = useState('')
  const [offset, setOffset] = useState(0)
  const [feedback, setFeedback] = useState<string | null>(null)
  const [feedbackTone, setFeedbackTone] = useState<'success' | 'danger'>('success')
  const [exporting, setExporting] = useState(false)

  const query = useQuery({
    queryKey: ['audit-events', { actionFilter, offset }],
    queryFn: () =>
      listAuditEvents({ limit: PAGE_LIMIT, action: actionFilter || undefined }),
    enabled: canRead,
  })

  const events: AuditEvent[] = query.data?.items ?? []
  const isLoading = query.isFetching
  const isError = query.isError
  const error = query.error as ApiError | null

  const openCount = events.filter((e) => e.outcome === 'success').length
  const failedCount = events.filter((e) => e.outcome !== 'success').length

  const handleExport = (format: 'csv' | 'json') => {
    setExporting(true)
    try {
      if (format === 'csv') {
        exportAuditEventsToCsv(events)
      } else {
        exportAuditEventsToJson(events)
      }
      setFeedback(`Exported ${events.length} audit events as ${format.toUpperCase()}.`)
      setFeedbackTone('success')
    } catch {
      setFeedback('Export failed.')
      setFeedbackTone('danger')
    } finally {
      setExporting(false)
    }
  }

  if (!canRead) {
    return (
      <Card padded>
        <Alert tone="danger">
          You do not have permission to view audit events ({'audit.read'} required).
        </Alert>
      </Card>
    )
  }

  if (isError) {
    return (
      <Card padded>
        <Alert tone="danger">
          {error instanceof ApiError ? error.message : 'Failed to load audit events.'}
        </Alert>
      </Card>
    )
  }

  return (
    <div className="space-y-4">
      <Card padded>
        <div className="flex items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-[var(--color-ink)]">Audit Trail</h2>
            <p className="text-xs text-[var(--color-ink-muted)]">
              Immutable audit trail for this workspace. Server enforces tenant isolation.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Button
              variant="secondary"
              size="sm"
              onClick={() => handleExport('csv')}
              disabled={exporting || events.length === 0}
            >
              {exporting ? 'Exporting…' : 'Export CSV'}
            </Button>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => handleExport('json')}
              disabled={exporting || events.length === 0}
            >
              Export JSON
            </Button>
          </div>
        </div>
        <div className="mt-4 flex gap-6 text-xs">
          <StatCard label="Total events" value={events.length} hint="all outcomes" accent="blue" />
          <StatCard label="Successful" value={openCount} hint="outcome=success" accent="green" />
          <StatCard label="Failed" value={failedCount} hint="outcome≠success" accent="red" />
        </div>
      </Card>

      {feedback && (
        <Alert tone={feedbackTone} className="mb-3">
          {feedback}
        </Alert>
      )}

      <Card padded>
        <div className="flex items-center gap-3 mb-3">
          <input
            type="text"
            placeholder="Filter by action (e.g. library.document.created)"
            value={actionFilter}
            onChange={(e) => setActionFilter(e.target.value)}
            className="border border-[var(--color-border)] rounded-[var(--radius-field)] px-3 py-1.5 text-sm text-[var(--color-ink)] focus:outline-none focus:ring-1 focus:ring-[#2D7A3E]"
          />
          <Button
            variant="secondary"
            size="sm"
            onClick={() => setOffset(0)}
            disabled={isLoading}
          >
            Refresh
          </Button>
        </div>
        <TableContainer>
          <Table>
            <thead>
              <tr>
                <Th>Occurred at</Th>
                <Th>Action</Th>
                <Th>Resource kind</Th>
                <Th>Resource ID</Th>
                <Th>Actor ID</Th>
                <Th>Outcome</Th>
              </tr>
            </thead>
            <tbody>
              {events.map((e) => (
                <tr key={e.id}>
                  <Td>{new Date(e.occurred_at).toLocaleString()}</Td>
                  <Td className="font-mono text-xs">{e.action}</Td>
                  <Td className="text-xs">{e.resource_kind}</Td>
                  <Td className="text-xs">{e.resource_id ?? '—'}</Td>
                  <Td className="text-xs">{e.actor_id ?? '—'}</Td>
                  <Td>
                    <Badge
                      tone={e.outcome === 'success' ? 'success' : 'danger'}
                    >
                      {e.outcome}
                    </Badge>
                  </Td>
                </tr>
              ))}
              {events.length === 0 && (
                <tr>
                  <Td colSpan={6} className="text-[var(--color-ink-muted)] text-xs">
                    No audit events recorded yet.
                  </Td>
                </tr>
              )}
            </tbody>
          </Table>
        </TableContainer>
        {events.length === PAGE_LIMIT && (
          <p className="mt-2 text-xs text-[var(--color-ink-muted)]">
            Showing first {PAGE_LIMIT} events. Use the action filter to narrow results.
          </p>
        )}
      </Card>
    </div>
  )
}
