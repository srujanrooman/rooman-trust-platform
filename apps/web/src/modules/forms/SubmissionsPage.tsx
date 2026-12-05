import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError } from '../../services/api'
import { useAuth } from '../../services/auth'
import { listSubmissions } from './api'
import type { SubmissionStatus } from './types'

const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

export function SubmissionsPage() {
  const { can } = useAuth()
  const hasAccess = can('form.read') || can('form.submit') || can('form.review')

  const [statusFilter, setStatusFilter] = useState<SubmissionStatus | ''>('')
  const [formIdFilter, setFormIdFilter] = useState('')
  const [vendorIdFilter, setVendorIdFilter] = useState('')

  const filters = {
    status: statusFilter || undefined,
    form_id: formIdFilter.trim() || undefined,
    vendor_id: vendorIdFilter.trim() || undefined,
  }

  const query = useQuery({
    queryKey: ['form-submissions', filters],
    queryFn: () => listSubmissions(filters),
    enabled: hasAccess,
  })

  if (!hasAccess) {
    return (
      <section>
        <h1 className="mb-2 text-2xl font-semibold">Form Submissions</h1>
        <p role="alert" className="text-red-700">
          You do not have permission to view form submissions.
        </p>
      </section>
    )
  }

  const items = query.data?.items ?? []

  return (
    <section className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <Link to="/forms" className="text-xs text-brand underline">
            ← Back to Forms
          </Link>
          <h1 className="mt-1 text-2xl font-semibold">Submissions Inbox</h1>
        </div>
      </div>

      <div className="flex flex-wrap gap-3 rounded border bg-white p-4">
        <div>
          <label htmlFor="sub-filter-status" className="block text-xs font-medium text-slate-600">
            Status
          </label>
          <select
            id="sub-filter-status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value as SubmissionStatus | '')}
            className="mt-1 rounded border px-2 py-1.5 text-sm"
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
          <label htmlFor="sub-filter-form" className="block text-xs font-medium text-slate-600">
            Form ID
          </label>
          <input
            id="sub-filter-form"
            value={formIdFilter}
            onChange={(e) => setFormIdFilter(e.target.value)}
            placeholder="Optional form UUID"
            className="mt-1 rounded border px-2 py-1.5 text-sm"
          />
        </div>
        <div>
          <label htmlFor="sub-filter-vendor" className="block text-xs font-medium text-slate-600">
            Vendor ID
          </label>
          <input
            id="sub-filter-vendor"
            value={vendorIdFilter}
            onChange={(e) => setVendorIdFilter(e.target.value)}
            placeholder="Optional vendor UUID"
            className="mt-1 rounded border px-2 py-1.5 text-sm"
          />
        </div>
      </div>

      {query.isPending && <p className="text-sm text-slate-600">Loading submissions…</p>}

      {query.isError && (
        <div
          role="alert"
          className="flex items-center justify-between rounded border border-red-200 bg-red-50 p-4 text-sm text-red-800"
        >
          <span>{errText(query.error)}</span>
          <button
            type="button"
            onClick={() => void query.refetch()}
            className="rounded border border-red-300 bg-white px-3 py-1 font-medium text-red-800"
          >
            Retry
          </button>
        </div>
      )}

      {query.isSuccess && items.length === 0 && (
        <div className="rounded border bg-white p-6 text-center text-sm text-slate-600">
          No submissions found.
        </div>
      )}

      {query.isSuccess && items.length > 0 && (
        <div className="overflow-x-auto rounded border bg-white">
          <table className="w-full text-left text-sm">
            <thead className="border-b bg-slate-50 text-xs uppercase text-slate-600">
              <tr>
                <th className="px-4 py-3">Submission</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Form ID</th>
                <th className="px-4 py-3">Version ID</th>
                <th className="px-4 py-3">Submitted</th>
                <th className="px-4 py-3">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y">
              {items.map((sub) => (
                <tr key={sub.id}>
                  <td className="px-4 py-3 font-mono text-xs">{sub.id}</td>
                  <td className="px-4 py-3">
                    <span className="rounded bg-slate-100 px-2 py-0.5 text-xs font-medium">
                      {sub.status}
                    </span>
                  </td>
                  <td className="px-4 py-3 font-mono text-xs">{sub.form_id}</td>
                  <td className="px-4 py-3 font-mono text-xs">{sub.form_version_id}</td>
                  <td className="px-4 py-3 text-xs">{sub.submitted_at ?? 'Not submitted'}</td>
                  <td className="px-4 py-3">
                    <Link
                      to={`/form-submissions/${sub.id}`}
                      className="text-xs text-brand underline"
                    >
                      Open
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
