import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError } from '../../services/api'
import { useAuth } from '../../services/auth'
import {
  Alert,
  Badge,
  Button,
  Card,
  Table,
  TableContainer,
  Td,
  Th,
  type BadgeTone,
} from '../../shared/theme'
import { downloadSubmissionsCsv, listSubmissions, moveSubmissionKanban } from './api'
import type { SubmissionStatus } from './types'

const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

function submissionTone(status: SubmissionStatus): BadgeTone {
  if (status === 'accepted') return 'success'
  if (status === 'rejected') return 'danger'
  if (status === 'returned_for_changes') return 'warning'
  if (status === 'submitted') return 'info'
  return 'neutral'
}

export function SubmissionsPage() {
  const { can } = useAuth()
  const qc = useQueryClient()
  const hasAccess = can('form.read') || can('form.submit') || can('form.review')
  const canReview = can('form.review')

  const [viewMode, setViewMode] = useState<'table' | 'kanban'>('table')
  const [dragSubId, setDragSubId] = useState<string | null>(null)
  const [kanbanErr, setKanbanErr] = useState<string | null>(null)

  const [statusFilter, setStatusFilter] = useState<SubmissionStatus | ''>('')
  const [formIdFilter, setFormIdFilter] = useState('')
  const [vendorIdFilter, setVendorIdFilter] = useState('')
  const [searchQuery, setSearchQuery] = useState('')
  const [sortBy, setSortBy] = useState<'created_at' | 'submitted_at' | 'status'>('created_at')
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('desc')

  const filters = {
    status: statusFilter || undefined,
    form_id: formIdFilter.trim() || undefined,
    vendor_id: vendorIdFilter.trim() || undefined,
    q: searchQuery.trim() || undefined,
    sort_by: sortBy,
    sort_dir: sortDir,
  }

  const query = useQuery({
    queryKey: ['form-submissions', filters],
    queryFn: () => listSubmissions(filters),
    enabled: hasAccess,
  })

  if (!hasAccess) {
    return (
      <section className="mx-auto max-w-6xl space-y-4">
        <h1 className="text-2xl font-semibold text-[var(--color-ink)]">Form Submissions</h1>
        <Alert tone="danger">You do not have permission to view form submissions.</Alert>
      </section>
    )
  }

  const items = query.data?.items ?? []

  return (
    <section className="mx-auto max-w-6xl space-y-6">
      <div>
        <Link to="/forms" className="text-xs font-medium text-[var(--color-link)] underline">
          ← Back to Forms
        </Link>
        <h1 className="mt-1 text-2xl font-semibold text-[var(--color-ink)]">Submissions Inbox</h1>
      </div>

      <Card className="flex flex-wrap gap-4">
        <div>
          <label
            htmlFor="sub-filter-status"
            className="block text-xs font-medium text-[var(--color-ink-muted)]"
          >
            Status
          </label>
          <select
            id="sub-filter-status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value as SubmissionStatus | '')}
            className="mt-1 rounded-[var(--radius-control)] border border-[var(--color-border-strong)] bg-[var(--color-surface-elevated)] px-3 py-1.5 text-sm text-[var(--color-ink)]"
          >
            <option value="">All statuses</option>
            <option value="draft">Draft</option>
            <option value="submitted">Submitted</option>
            <option value="returned_for_changes">Returned for changes</option>
            <option value="accepted">Accepted</option>
            <option value="rejected">Rejected</option>
          </select>
        </div>
        <div>
          <label
            htmlFor="sub-filter-form"
            className="block text-xs font-medium text-[var(--color-ink-muted)]"
          >
            Form ID
          </label>
          <input
            id="sub-filter-form"
            value={formIdFilter}
            onChange={(e) => setFormIdFilter(e.target.value)}
            placeholder="Optional form UUID"
            className="mt-1 rounded-[var(--radius-control)] border border-[var(--color-border-strong)] bg-[var(--color-surface-elevated)] px-3 py-1.5 text-sm text-[var(--color-ink)]"
          />
        </div>
        <div>
          <label
            htmlFor="sub-filter-vendor"
            className="block text-xs font-medium text-[var(--color-ink-muted)]"
          >
            Vendor ID
          </label>
          <input
            id="sub-filter-vendor"
            value={vendorIdFilter}
            onChange={(e) => setVendorIdFilter(e.target.value)}
            placeholder="Optional vendor UUID"
            className="mt-1 rounded-[var(--radius-control)] border border-[var(--color-border-strong)] bg-[var(--color-surface-elevated)] px-3 py-1.5 text-sm text-[var(--color-ink)]"
          />
        </div>
        <div>
          <label
            htmlFor="sub-filter-q"
            className="block text-xs font-medium text-[var(--color-ink-muted)]"
          >
            Search
          </label>
          <input
            id="sub-filter-q"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search answers or email"
            className="mt-1 rounded-[var(--radius-control)] border border-[var(--color-border-strong)] bg-[var(--color-surface-elevated)] px-3 py-1.5 text-sm text-[var(--color-ink)]"
          />
        </div>
        <div>
          <label
            htmlFor="sub-sort-by"
            className="block text-xs font-medium text-[var(--color-ink-muted)]"
          >
            Sort
          </label>
          <div className="mt-1 flex gap-1">
            <select
              id="sub-sort-by"
              value={sortBy}
              onChange={(e) =>
                setSortBy(e.target.value as 'created_at' | 'submitted_at' | 'status')
              }
              className="rounded-[var(--radius-control)] border border-[var(--color-border-strong)] bg-[var(--color-surface-elevated)] px-2 py-1.5 text-sm text-[var(--color-ink)]"
            >
              <option value="created_at">Created</option>
              <option value="submitted_at">Submitted</option>
              <option value="status">Status</option>
            </select>
            <select
              aria-label="Sort direction"
              value={sortDir}
              onChange={(e) => setSortDir(e.target.value as 'asc' | 'desc')}
              className="rounded-[var(--radius-control)] border border-[var(--color-border-strong)] bg-[var(--color-surface-elevated)] px-2 py-1.5 text-sm text-[var(--color-ink)]"
            >
              <option value="desc">Desc</option>
              <option value="asc">Asc</option>
            </select>
          </div>
        </div>
        <div className="flex items-end gap-2">
          <Button
            variant="secondary"
            size="sm"
            onClick={() => setViewMode((m) => (m === 'table' ? 'kanban' : 'table'))}
          >
            {viewMode === 'table' ? 'Kanban View' : 'Table View'}
          </Button>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => {
              void downloadSubmissionsCsv(filters).then((blob) => {
                const url = URL.createObjectURL(blob)
                const a = document.createElement('a')
                a.href = url
                a.download = 'form-submissions.csv'
                a.click()
                URL.revokeObjectURL(url)
              })
            }}
          >
            Export CSV
          </Button>
        </div>
      </Card>

      {kanbanErr && <Alert tone="danger">{kanbanErr}</Alert>}

      {query.isPending ? (
        <p className="text-sm text-[var(--color-ink-muted)]">Loading submissions…</p>
      ) : null}

      {query.isError ? (
        <Alert tone="danger">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span>{errText(query.error)}</span>
            <Button variant="secondary" size="sm" onClick={() => void query.refetch()}>
              Retry
            </Button>
          </div>
        </Alert>
      ) : null}

      {query.isSuccess && items.length === 0 ? (
        <Card className="py-8 text-center text-sm text-[var(--color-ink-muted)]">
          No submissions found.
        </Card>
      ) : null}

      {query.isSuccess && items.length > 0 && viewMode === 'kanban' ? (
        <div className="grid gap-4 md:grid-cols-4">
          {(['submitted', 'returned_for_changes', 'accepted', 'rejected'] as const).map((col) => {
            const colItems = items.filter((s) => s.status === col)
            return (
              <div
                key={col}
                onDragOver={(e) => {
                  if (canReview) e.preventDefault()
                }}
                onDrop={() => {
                  if (!canReview || !dragSubId) return
                  setKanbanErr(null)
                  const reason = col === 'accepted' ? undefined : `Moved via Kanban to ${col}`
                  void moveSubmissionKanban(dragSubId, col, reason)
                    .then(() => qc.invalidateQueries({ queryKey: ['form-submissions'] }))
                    .catch((e) => setKanbanErr(errText(e)))
                  setDragSubId(null)
                }}
                className="space-y-2 rounded-lg border bg-slate-50 p-3"
              >
                <div className="flex items-center justify-between text-xs font-semibold uppercase text-slate-700">
                  <span>{col.replace(/_/g, ' ')}</span>
                  <span>{colItems.length}</span>
                </div>
                {colItems.map((sub) => (
                  <div
                    key={sub.id}
                    draggable={canReview}
                    onDragStart={() => setDragSubId(sub.id)}
                    className="rounded border bg-white p-2.5 text-xs shadow-sm"
                  >
                    <div className="font-mono text-[11px] text-slate-600">{sub.id.slice(0, 8)}</div>
                    <div className="mt-1">
                      <Link
                        to={`/form-submissions/${sub.id}`}
                        className="font-medium text-[var(--color-link)] underline"
                      >
                        Open
                      </Link>
                    </div>
                  </div>
                ))}
              </div>
            )
          })}
        </div>
      ) : null}

      {query.isSuccess && items.length > 0 && viewMode === 'table' ? (
        <TableContainer>
          <Table>
            <thead>
              <tr>
                <Th>Submission</Th>
                <Th>Status</Th>
                <Th>Form ID</Th>
                <Th>Version ID</Th>
                <Th>Submitted</Th>
                <Th>Actions</Th>
              </tr>
            </thead>
            <tbody>
              {items.map((sub) => (
                <tr key={sub.id} className="hover:bg-[var(--color-surface)]">
                  <Td className="font-mono text-xs">{sub.id}</Td>
                  <Td>
                    <Badge tone={submissionTone(sub.status)}>{sub.status}</Badge>
                  </Td>
                  <Td className="font-mono text-xs">{sub.form_id}</Td>
                  <Td className="font-mono text-xs">{sub.form_version_id}</Td>
                  <Td className="tabular-nums text-xs text-[var(--color-ink-muted)]">
                    {sub.submitted_at ?? 'Not submitted'}
                  </Td>
                  <Td>
                    <Link
                      to={`/form-submissions/${sub.id}`}
                      className="text-xs font-medium text-[var(--color-link)] underline"
                    >
                      Open
                    </Link>
                  </Td>
                </tr>
              ))}
            </tbody>
          </Table>
        </TableContainer>
      ) : null}
    </section>
  )
}
