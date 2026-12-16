import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { apiFetch, ApiError } from '../../services/api'
import { useAuth } from '../../services/auth'
import {
  Alert,
  Badge,
  Button,
  Input,
  PageHeader,
  Select,
  Table,
  TableContainer,
  Td,
  Th,
} from '../../shared/theme'

interface AuditEventItem {
  id: string
  occurred_at: string
  actor_id: string | null
  action: string
  resource_kind: string
  resource_id: string | null
  outcome: string
  metadata: Record<string, unknown>
}

interface AuditEventsResponse {
  total?: number
  limit?: number
  offset?: number
  items: AuditEventItem[]
}

const PAGE_SIZE = 25

export function AuditPage() {
  const { can } = useAuth()
  const canRead = can('audit.read')

  const [page, setPage] = useState(0)
  const [action, setAction] = useState('')
  const [resourceKind, setResourceKind] = useState('')

  const auditQ = useQuery({
    queryKey: ['audit', 'events', page, action, resourceKind],
    queryFn: () => {
      const params = new URLSearchParams({
        limit: String(PAGE_SIZE),
        offset: String(page * PAGE_SIZE),
      })
      if (action.trim()) params.set('action', action.trim())
      if (resourceKind) params.set('resource_kind', resourceKind)
      return apiFetch<AuditEventsResponse>(`/api/v1/audit-events?${params.toString()}`)
    },
    enabled: canRead,
  })

  if (!canRead) {
    return (
      <div className="space-y-4">
        <PageHeader
          eyebrow="Rooman Trust · Audit"
          title="Audit Log"
          description="Immutable tenant audit trail."
        />
        <Alert tone="warning" title="Permission required">
          Your role does not include <code>audit.read</code>.
        </Alert>
      </div>
    )
  }

  const events = auditQ.data?.items ?? []
  const total = auditQ.data?.total ?? events.length
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE))

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Rooman Trust · Audit"
        title="Audit Log"
        description="Tenant-scoped audit trail of authentication, governance, and module actions."
      />

      <div className="grid gap-3 sm:grid-cols-3 items-end">
        <Input
          label="Filter by exact action"
          placeholder="e.g. vendor.created, auth.login"
          value={action}
          onChange={(e) => {
            setAction(e.target.value)
            setPage(0)
          }}
        />
        <Select
          label="Resource kind"
          value={resourceKind}
          onChange={(e) => {
            setResourceKind(e.target.value)
            setPage(0)
          }}
        >
          <option value="">All resources</option>
          <option value="vendor">vendor</option>
          <option value="contract">contract</option>
          <option value="form">form</option>
          <option value="vault_item">vault_item</option>
          <option value="workflow">workflow</option>
          <option value="tenant">tenant</option>
          <option value="user">user</option>
        </Select>
        <div className="flex items-center gap-2">
          <Button
            variant="secondary"
            onClick={() => {
              setAction('')
              setResourceKind('')
              setPage(0)
            }}
          >
            Reset filters
          </Button>
          <Button variant="secondary" onClick={() => auditQ.refetch()}>
            Refresh
          </Button>
        </div>
      </div>

      {auditQ.isError && (
        <Alert tone="danger" title="Failed to load audit events">
          {auditQ.error instanceof ApiError ? auditQ.error.message : 'Unable to fetch audit trail.'}
        </Alert>
      )}

      {auditQ.isLoading ? (
        <p className="text-sm text-[var(--color-ink-muted)]">Loading audit events…</p>
      ) : events.length === 0 ? (
        <p className="text-sm text-[var(--color-ink-muted)]">
          No audit events match the current filter.
        </p>
      ) : (
        <TableContainer>
          <Table>
            <thead>
              <tr>
                <Th>Occurred</Th>
                <Th>Action</Th>
                <Th>Resource</Th>
                <Th>Outcome</Th>
                <Th>Actor</Th>
              </tr>
            </thead>
            <tbody>
              {events.map((ev) => (
                <tr key={ev.id}>
                  <Td className="whitespace-nowrap text-xs text-[var(--color-ink-muted)]">
                    {new Date(ev.occurred_at).toLocaleString()}
                  </Td>
                  <Td className="font-mono text-xs">{ev.action}</Td>
                  <Td className="text-xs">
                    <span>{ev.resource_kind}</span>
                    {ev.resource_id ? (
                      <span className="ml-1 font-mono text-[var(--color-ink-muted)]">
                        {ev.resource_id.slice(0, 8)}
                      </span>
                    ) : null}
                  </Td>
                  <Td>
                    <Badge tone={ev.outcome === 'success' ? 'success' : 'warning'}>
                      {ev.outcome}
                    </Badge>
                  </Td>
                  <Td className="font-mono text-xs text-[var(--color-ink-muted)]">
                    {ev.actor_id ? ev.actor_id.slice(0, 8) : 'system'}
                  </Td>
                </tr>
              ))}
            </tbody>
          </Table>
        </TableContainer>
      )}

      <div className="flex items-center justify-between text-xs text-[var(--color-ink-muted)]">
        <span>
          Showing {events.length} of {total} event{total === 1 ? '' : 's'} (page {page + 1} of{' '}
          {totalPages})
        </span>
        <div className="flex gap-2">
          <Button
            variant="secondary"
            size="sm"
            disabled={page === 0}
            onClick={() => setPage((p) => Math.max(0, p - 1))}
          >
            Previous
          </Button>
          <Button
            variant="secondary"
            size="sm"
            disabled={page + 1 >= totalPages}
            onClick={() => setPage((p) => p + 1)}
          >
            Next
          </Button>
        </div>
      </div>
    </div>
  )
}
