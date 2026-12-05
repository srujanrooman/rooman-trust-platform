import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { ApiError } from '../../services/api'
import { useAuth } from '../../services/auth'
import { createControl, listControls, updateControl } from './api'
import { ComplianceLayout } from './ComplianceLayout'
import type { ControlStatus } from './types'

const PAGE_LIMIT = 50
const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

export function ControlsPage() {
  const { can } = useAuth()
  const qc = useQueryClient()
  const canRead = can('privacy.read')
  const canManage = can('privacy.evidence.manage')

  const [frameworkFilter, setFrameworkFilter] = useState('')
  const [statusFilter, setStatusFilter] = useState<'' | ControlStatus>('')
  const [offset, setOffset] = useState(0)

  const [controlCode, setControlCode] = useState('')
  const [framework, setFramework] = useState('GDPR')
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [status, setStatus] = useState<ControlStatus>('not_started')
  const [formError, setFormError] = useState<string | null>(null)
  const [feedback, setFeedback] = useState<string | null>(null)

  const queryKey = ['privacy-controls', { frameworkFilter, statusFilter, offset }]
  const listQuery = useQuery({
    queryKey,
    queryFn: () =>
      listControls({
        framework: frameworkFilter.trim() || undefined,
        status: statusFilter || undefined,
        limit: PAGE_LIMIT,
        offset,
      }),
    enabled: canRead,
  })

  const createMut = useMutation({
    mutationFn: createControl,
    onSuccess: (created) => {
      setControlCode('')
      setTitle('')
      setDescription('')
      setStatus('not_started')
      setFormError(null)
      setFeedback(`Created control ${created.control_code}.`)
      void qc.invalidateQueries({ queryKey: ['privacy-controls'] })
    },
  })

  const statusMut = useMutation({
    mutationFn: ({ id, nextStatus }: { id: string; nextStatus: ControlStatus }) =>
      updateControl(id, { status: nextStatus }),
    onSuccess: (updated) => {
      setFeedback(`Updated ${updated.control_code} to ${updated.status}.`)
      void qc.invalidateQueries({ queryKey: ['privacy-controls'] })
    },
  })

  const handleCreate = (e: FormEvent) => {
    e.preventDefault()
    setFormError(null)
    setFeedback(null)
    if (!controlCode.trim() || !framework.trim() || !title.trim() || !description.trim()) {
      setFormError('Control code, framework, title, and description are required.')
      return
    }
    createMut.mutate({
      control_code: controlCode.trim(),
      framework: framework.trim(),
      title: title.trim(),
      description: description.trim(),
      status,
    })
  }

  const items = listQuery.data?.items ?? []

  return (
    <ComplianceLayout title="Compliance Controls">
      {feedback && (
        <p
          role="status"
          className="rounded border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800"
        >
          {feedback}
        </p>
      )}
      {(listQuery.isError || createMut.isError || statusMut.isError) && (
        <p
          role="alert"
          className="rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800"
        >
          {errText(listQuery.error ?? createMut.error ?? statusMut.error)}
        </p>
      )}

      <div className="space-y-4 rounded border bg-white p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="text-sm text-slate-600">Showing {items.length} loaded control(s)</div>
          <div className="flex flex-wrap gap-2">
            <input
              type="text"
              aria-label="Filter by framework"
              placeholder="Framework (e.g. GDPR)"
              value={frameworkFilter}
              onChange={(e) => {
                setOffset(0)
                setFrameworkFilter(e.target.value)
              }}
              className="rounded border px-2 py-1 text-sm"
            />
            <select
              aria-label="Filter by control status"
              value={statusFilter}
              onChange={(e) => {
                setOffset(0)
                setStatusFilter(e.target.value as '' | ControlStatus)
              }}
              className="rounded border px-2 py-1 text-sm"
            >
              <option value="">All statuses</option>
              <option value="not_started">not_started</option>
              <option value="in_progress">in_progress</option>
              <option value="implemented">implemented</option>
              <option value="needs_review">needs_review</option>
            </select>
          </div>
        </div>

        {!canRead ? (
          <p className="text-sm text-slate-600">
            You do not have `privacy.read` permission to list controls.
          </p>
        ) : listQuery.isPending ? (
          <p aria-live="polite" className="text-sm text-slate-600">
            Loading controls…
          </p>
        ) : items.length === 0 ? (
          <p className="text-sm text-slate-600">No compliance controls found.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-sm">
              <thead>
                <tr className="border-b text-slate-600">
                  <th className="py-2 pr-3">Code</th>
                  <th className="py-2 pr-3">Framework</th>
                  <th className="py-2 pr-3">Title</th>
                  <th className="py-2 pr-3">Status</th>
                  <th className="py-2">Actions</th>
                </tr>
              </thead>
              <tbody>
                {items.map((ctrl) => (
                  <tr key={ctrl.id} className="border-b last:border-b-0">
                    <td className="py-2 pr-3 font-medium">{ctrl.control_code}</td>
                    <td className="py-2 pr-3">{ctrl.framework}</td>
                    <td className="py-2 pr-3">{ctrl.title}</td>
                    <td className="py-2 pr-3">
                      {canManage ? (
                        <select
                          aria-label={`Status for ${ctrl.control_code}`}
                          value={ctrl.status}
                          disabled={statusMut.isPending}
                          onChange={(e) =>
                            statusMut.mutate({
                              id: ctrl.id,
                              nextStatus: e.target.value as ControlStatus,
                            })
                          }
                          className="rounded border px-2 py-1 text-xs"
                        >
                          <option value="not_started">not_started</option>
                          <option value="in_progress">in_progress</option>
                          <option value="implemented">implemented</option>
                          <option value="needs_review">needs_review</option>
                        </select>
                      ) : (
                        ctrl.status
                      )}
                    </td>
                    <td className="py-2">
                      <Link to={`/compliance/controls/${ctrl.id}`} className="text-brand underline">
                        Open &amp; Evidence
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
      </div>

      {canManage && (
        <form onSubmit={handleCreate} className="space-y-3 rounded border bg-white p-4">
          <h2 className="text-lg font-medium">Create Compliance Control</h2>
          {formError && (
            <p role="alert" className="text-sm text-red-700">
              {formError}
            </p>
          )}
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Control Code</span>
              <input
                type="text"
                value={controlCode}
                onChange={(e) => setControlCode(e.target.value)}
                placeholder="GDPR-ART-30"
                className="w-full rounded border px-3 py-1.5"
                required
              />
            </label>
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Framework</span>
              <input
                type="text"
                value={framework}
                onChange={(e) => setFramework(e.target.value)}
                className="w-full rounded border px-3 py-1.5"
                required
              />
            </label>
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Title</span>
              <input
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                className="w-full rounded border px-3 py-1.5"
                required
              />
            </label>
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Status</span>
              <select
                value={status}
                onChange={(e) => setStatus(e.target.value as ControlStatus)}
                className="w-full rounded border px-3 py-1.5"
              >
                <option value="not_started">not_started</option>
                <option value="in_progress">in_progress</option>
                <option value="implemented">implemented</option>
                <option value="needs_review">needs_review</option>
              </select>
            </label>
            <label className="block text-sm sm:col-span-2">
              <span className="mb-1 block font-medium">Description</span>
              <textarea
                rows={2}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                className="w-full rounded border px-3 py-1.5"
                required
              />
            </label>
          </div>
          <button
            type="submit"
            disabled={createMut.isPending}
            className="rounded bg-brand px-4 py-1.5 text-sm font-medium text-white disabled:opacity-50"
          >
            {createMut.isPending ? 'Creating…' : 'Create Control'}
          </button>
        </form>
      )}
    </ComplianceLayout>
  )
}
