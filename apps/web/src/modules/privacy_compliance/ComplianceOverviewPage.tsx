import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { ApiError } from '../../services/api'
import { useAuth } from '../../services/auth'
import { Card, IconCompliance, StatCard } from '../../shared/theme'
import { createPrivacyRequest, listPrivacyRequests } from './api'
import { ComplianceLayout } from './ComplianceLayout'
import type { DsarKind, DsarStatus } from './types'

const PAGE_LIMIT = 50
const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

export function ComplianceOverviewPage() {
  const { can } = useAuth()
  const qc = useQueryClient()
  const canRead = can('privacy.read')
  const canManage = can('privacy.request.manage')

  const [statusFilter, setStatusFilter] = useState<'' | DsarStatus>('')
  const [kindFilter, setKindFilter] = useState<'' | DsarKind>('')
  const [offset, setOffset] = useState(0)

  const [requestNumber, setRequestNumber] = useState('')
  const [kind, setKind] = useState<DsarKind>('access')
  const [subjectRef, setSubjectRef] = useState('')
  const [subjectEmail, setSubjectEmail] = useState('')
  const [requesterName, setRequesterName] = useState('')
  const [formError, setFormError] = useState<string | null>(null)
  const [feedback, setFeedback] = useState<string | null>(null)

  const queryKey = ['privacy-requests', { statusFilter, kindFilter, offset }]
  const listQuery = useQuery({
    queryKey,
    queryFn: () =>
      listPrivacyRequests({
        status: statusFilter || undefined,
        kind: kindFilter || undefined,
        limit: PAGE_LIMIT,
        offset,
      }),
    enabled: canRead,
  })

  const createMut = useMutation({
    mutationFn: createPrivacyRequest,
    onSuccess: (created) => {
      setRequestNumber('')
      setSubjectRef('')
      setSubjectEmail('')
      setRequesterName('')
      setFormError(null)
      setFeedback(`Created DSAR ${created.request_number}.`)
      void qc.invalidateQueries({ queryKey: ['privacy-requests'] })
    },
  })

  const handleCreate = (e: FormEvent) => {
    e.preventDefault()
    setFormError(null)
    setFeedback(null)
    if (!requestNumber.trim() || !subjectRef.trim()) {
      setFormError('Request number and subject reference are required.')
      return
    }
    createMut.mutate({
      request_number: requestNumber.trim(),
      kind,
      subject_ref: subjectRef.trim(),
      subject_email: subjectEmail.trim() || null,
      requester_name: requesterName.trim() || null,
    })
  }

  const items = listQuery.data?.items ?? []
  const openCount = items.filter(
    (d) => !['fulfilled', 'rejected', 'closed'].includes(d.status),
  ).length
  const heldCount = items.filter((d) => d.legal_hold_blocked).length

  return (
    <ComplianceLayout title="DSAR Management">
      <div className="grid gap-4 sm:grid-cols-3">
        <StatCard
          label="DSAR Requests"
          value={listQuery.isPending ? '…' : items.length}
          hint="Data subject requests"
          accent="blue"
          icon={<IconCompliance className="h-5 w-5" />}
        />
        <StatCard
          label="Open / In Progress"
          value={listQuery.isPending ? '…' : openCount}
          hint="Awaiting fulfillment"
          accent="warning"
        />
        <StatCard
          label="On Legal Hold"
          value={listQuery.isPending ? '…' : heldCount}
          hint="Deletion paused"
          accent="danger"
        />
      </div>
      {feedback && (
        <p
          role="status"
          className="rounded border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800"
        >
          {feedback}
        </p>
      )}
      {(listQuery.isError || createMut.isError) && (
        <p
          role="alert"
          className="rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800"
        >
          {errText(listQuery.error ?? createMut.error)}
        </p>
      )}

      <Card className="space-y-4 p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="text-sm text-slate-600">Showing {items.length} loaded request(s)</div>
          <div className="flex flex-wrap gap-2">
            <select
              aria-label="Filter by DSAR status"
              value={statusFilter}
              onChange={(e) => {
                setOffset(0)
                setStatusFilter(e.target.value as '' | DsarStatus)
              }}
              className="rounded border px-2 py-1 text-sm"
            >
              <option value="">All statuses</option>
              <option value="received">Received</option>
              <option value="identity_verified">Identity verified</option>
              <option value="in_progress">In progress</option>
              <option value="fulfilled">Fulfilled</option>
              <option value="partially_fulfilled">Partially fulfilled</option>
              <option value="rejected">Rejected</option>
              <option value="closed">Closed</option>
            </select>
            <select
              aria-label="Filter by DSAR kind"
              value={kindFilter}
              onChange={(e) => {
                setOffset(0)
                setKindFilter(e.target.value as '' | DsarKind)
              }}
              className="rounded border px-2 py-1 text-sm"
            >
              <option value="">All kinds</option>
              <option value="access">Access</option>
              <option value="erasure">Erasure</option>
              <option value="rectification">Rectification</option>
              <option value="portability">Portability</option>
              <option value="restriction">Restriction</option>
            </select>
          </div>
        </div>

        {!canRead ? (
          <p className="text-sm text-slate-600">
            You do not have `privacy.read` permission to list requests.
          </p>
        ) : listQuery.isPending ? (
          <p aria-live="polite" className="text-sm text-slate-600">
            Loading privacy requests…
          </p>
        ) : items.length === 0 ? (
          <p className="text-sm text-slate-600">No privacy requests found.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-sm">
              <thead>
                <tr className="border-b text-slate-600">
                  <th className="py-2 pr-3">Request #</th>
                  <th className="py-2 pr-3">Kind</th>
                  <th className="py-2 pr-3">Subject Ref</th>
                  <th className="py-2 pr-3">Status</th>
                  <th className="py-2 pr-3">Legal Hold</th>
                  <th className="py-2">Action</th>
                </tr>
              </thead>
              <tbody>
                {items.map((req) => (
                  <tr key={req.id} className="border-b last:border-b-0">
                    <td className="py-2 pr-3 font-medium">{req.request_number}</td>
                    <td className="py-2 pr-3">{req.kind}</td>
                    <td className="py-2 pr-3 font-mono text-xs">{req.subject_ref}</td>
                    <td className="py-2 pr-3">{req.status}</td>
                    <td className="py-2 pr-3">
                      {req.legal_hold_blocked ? (
                        <span className="rounded bg-red-100 px-2 py-0.5 text-xs font-medium text-red-800">
                          blocked_by_hold
                        </span>
                      ) : (
                        '—'
                      )}
                    </td>
                    <td className="py-2">
                      <Link to={`/compliance/requests/${req.id}`} className="text-brand underline">
                        Open
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <div className="flex items-center justify-between pt-2 text-sm">
          <button
            type="button"
            disabled={offset === 0}
            onClick={() => setOffset((o) => Math.max(0, o - PAGE_LIMIT))}
            className="rounded border px-3 py-1 disabled:opacity-50"
          >
            Previous
          </button>
          <button
            type="button"
            disabled={items.length < PAGE_LIMIT}
            onClick={() => setOffset((o) => o + PAGE_LIMIT)}
            className="rounded border px-3 py-1 disabled:opacity-50"
          >
            Next
          </button>
        </div>
      </Card>

      {canManage && (
        <form onSubmit={handleCreate} className="space-y-3 rounded border bg-white p-4">
          <h2 className="text-lg font-medium">Create DSAR</h2>
          {formError && (
            <p role="alert" className="text-sm text-red-700">
              {formError}
            </p>
          )}
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Request Number</span>
              <input
                type="text"
                value={requestNumber}
                onChange={(e) => setRequestNumber(e.target.value)}
                placeholder="DSAR-2026-001"
                className="w-full rounded border px-3 py-1.5"
                required
              />
            </label>
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Kind</span>
              <select
                value={kind}
                onChange={(e) => setKind(e.target.value as DsarKind)}
                className="w-full rounded border px-3 py-1.5"
              >
                <option value="access">access</option>
                <option value="erasure">erasure</option>
                <option value="rectification">rectification</option>
                <option value="portability">portability</option>
                <option value="restriction">restriction</option>
              </select>
            </label>
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Subject Reference</span>
              <input
                type="text"
                value={subjectRef}
                onChange={(e) => setSubjectRef(e.target.value)}
                placeholder="subject:user-123"
                className="w-full rounded border px-3 py-1.5"
                required
              />
            </label>
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Subject Email (optional)</span>
              <input
                type="email"
                value={subjectEmail}
                onChange={(e) => setSubjectEmail(e.target.value)}
                className="w-full rounded border px-3 py-1.5"
              />
            </label>
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Requester Name (optional)</span>
              <input
                type="text"
                value={requesterName}
                onChange={(e) => setRequesterName(e.target.value)}
                className="w-full rounded border px-3 py-1.5"
              />
            </label>
          </div>
          <button
            type="submit"
            disabled={createMut.isPending}
            className="rounded bg-brand px-4 py-1.5 text-sm font-medium text-white disabled:opacity-50"
          >
            {createMut.isPending ? 'Creating…' : 'Create DSAR'}
          </button>
        </form>
      )}
    </ComplianceLayout>
  )
}
