import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { ApiError } from '../../services/api'
import { useAuth } from '../../services/auth'
import { listLegalHolds, placeLegalHold, releaseLegalHold } from './api'
import { ComplianceLayout } from './ComplianceLayout'
import type { PrivacyModuleScope } from './types'

const PAGE_LIMIT = 50
const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

export function LegalHoldsPage() {
  const { can } = useAuth()
  const qc = useQueryClient()
  const canRead = can('privacy.read')
  const canManage = can('privacy.hold.manage')

  const [statusFilter, setStatusFilter] = useState<'' | 'active' | 'released'>('')
  const [scopeFilter, setScopeFilter] = useState<'' | PrivacyModuleScope>('')
  const [offset, setOffset] = useState(0)

  const [holdCode, setHoldCode] = useState('')
  const [scopeModule, setScopeModule] = useState<PrivacyModuleScope>('vendors')
  const [reasonCode, setReasonCode] = useState('LITIGATION')
  const [reason, setReason] = useState('')
  const [scopeSubjectId, setScopeSubjectId] = useState('')
  const [scopeSubjectRef, setScopeSubjectRef] = useState('')
  const [notes, setNotes] = useState('')
  const [releaseReasonById, setReleaseReasonById] = useState<Record<string, string>>({})
  const [formError, setFormError] = useState<string | null>(null)
  const [feedback, setFeedback] = useState<string | null>(null)

  const queryKey = ['privacy-legal-holds', { statusFilter, scopeFilter, offset }]
  const listQuery = useQuery({
    queryKey,
    queryFn: () =>
      listLegalHolds({
        status: statusFilter || undefined,
        scope_module: scopeFilter || undefined,
        limit: PAGE_LIMIT,
        offset,
      }),
    enabled: canRead,
  })

  const placeMut = useMutation({
    mutationFn: placeLegalHold,
    onSuccess: (created) => {
      setHoldCode('')
      setReason('')
      setScopeSubjectId('')
      setScopeSubjectRef('')
      setNotes('')
      setFormError(null)
      setFeedback(`Placed legal hold ${created.hold_code}.`)
      void qc.invalidateQueries({ queryKey: ['privacy-legal-holds'] })
    },
  })

  const releaseMut = useMutation({
    mutationFn: ({ holdId, releaseReason }: { holdId: string; releaseReason: string }) =>
      releaseLegalHold(holdId, { release_reason: releaseReason }),
    onSuccess: (updated) => {
      setFeedback(`Released legal hold ${updated.hold_code}.`)
      void qc.invalidateQueries({ queryKey: ['privacy-legal-holds'] })
    },
  })

  const handlePlace = (e: FormEvent) => {
    e.preventDefault()
    setFormError(null)
    setFeedback(null)

    const cleanSubId = scopeSubjectId.trim()
    const cleanSubRef = scopeSubjectRef.trim()
    if (!holdCode.trim() || !reasonCode.trim() || !reason.trim()) {
      setFormError('Hold code, reason code, and reason are required.')
      return
    }
    if (cleanSubId && cleanSubRef) {
      setFormError('Specify either scope_subject_id or scope_subject_ref, not both.')
      return
    }
    if (scopeModule === 'all' && cleanSubId) {
      setFormError('scope_subject_id cannot be used when scope_module is all.')
      return
    }

    placeMut.mutate({
      hold_code: holdCode.trim(),
      scope_module: scopeModule,
      reason_code: reasonCode.trim(),
      reason: reason.trim(),
      scope_subject_id: cleanSubId || null,
      scope_subject_ref: cleanSubRef || null,
      notes: notes.trim() || null,
    })
  }

  const handleRelease = (holdId: string, code: string) => {
    const releaseReason = (releaseReasonById[holdId] ?? '').trim()
    if (!releaseReason) {
      setFormError(`Release reason is required to release ${code}.`)
      return
    }
    if (!window.confirm(`Release legal hold ${code}? This is recorded as a human-only action.`)) {
      return
    }
    setFormError(null)
    setFeedback(null)
    releaseMut.mutate({ holdId, releaseReason })
  }

  const items = listQuery.data?.items ?? []

  return (
    <ComplianceLayout title="Legal Holds">
      {feedback && (
        <p
          role="status"
          className="rounded border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800"
        >
          {feedback}
        </p>
      )}
      {(listQuery.isError || placeMut.isError || releaseMut.isError || formError) && (
        <p
          role="alert"
          className="rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800"
        >
          {formError ?? errText(listQuery.error ?? placeMut.error ?? releaseMut.error)}
        </p>
      )}

      <div className="space-y-4 rounded border bg-white p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="text-sm text-slate-600">Showing {items.length} loaded hold(s)</div>
          <div className="flex flex-wrap gap-2">
            <select
              aria-label="Filter by hold status"
              value={statusFilter}
              onChange={(e) => {
                setOffset(0)
                setStatusFilter(e.target.value as '' | 'active' | 'released')
              }}
              className="rounded border px-2 py-1 text-sm"
            >
              <option value="">All statuses</option>
              <option value="active">active</option>
              <option value="released">released</option>
            </select>
            <select
              aria-label="Filter by hold scope module"
              value={scopeFilter}
              onChange={(e) => {
                setOffset(0)
                setScopeFilter(e.target.value as '' | PrivacyModuleScope)
              }}
              className="rounded border px-2 py-1 text-sm"
            >
              <option value="">All modules</option>
              <option value="vendors">vendors</option>
              <option value="contracts">contracts</option>
              <option value="forms">forms</option>
              <option value="documents">documents</option>
              <option value="all">all</option>
            </select>
          </div>
        </div>

        {!canRead ? (
          <p className="text-sm text-slate-600">
            You do not have `privacy.read` permission to list holds.
          </p>
        ) : listQuery.isPending ? (
          <p aria-live="polite" className="text-sm text-slate-600">
            Loading legal holds…
          </p>
        ) : items.length === 0 ? (
          <p className="text-sm text-slate-600">No legal holds found.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-sm">
              <thead>
                <tr className="border-b text-slate-600">
                  <th className="py-2 pr-3">Code</th>
                  <th className="py-2 pr-3">Module</th>
                  <th className="py-2 pr-3">Subject Scope</th>
                  <th className="py-2 pr-3">Reason Code</th>
                  <th className="py-2 pr-3">Status</th>
                  <th className="py-2 pr-3">Placed At</th>
                  <th className="py-2">Actions</th>
                </tr>
              </thead>
              <tbody>
                {items.map((h) => (
                  <tr key={h.id} className="border-b last:border-b-0">
                    <td className="py-2 pr-3 font-medium">{h.hold_code}</td>
                    <td className="py-2 pr-3">{h.scope_module}</td>
                    <td className="py-2 pr-3 font-mono text-xs">
                      {h.scope_subject_id ?? h.scope_subject_ref ?? 'Module-wide'}
                    </td>
                    <td className="py-2 pr-3">{h.reason_code}</td>
                    <td className="py-2 pr-3">
                      <span
                        className={`inline-block rounded px-2 py-0.5 text-xs font-medium ${
                          h.status === 'active'
                            ? 'bg-red-100 text-red-800'
                            : 'bg-slate-100 text-slate-700'
                        }`}
                      >
                        {h.status}
                      </span>
                    </td>
                    <td className="py-2 pr-3 text-xs text-slate-600">{h.placed_at}</td>
                    <td className="py-2">
                      {canManage && h.status === 'active' ? (
                        <div className="flex flex-wrap items-center gap-2">
                          <input
                            type="text"
                            aria-label={`Release reason for ${h.hold_code}`}
                            placeholder="Release reason"
                            value={releaseReasonById[h.id] ?? ''}
                            onChange={(e) =>
                              setReleaseReasonById((prev) => ({ ...prev, [h.id]: e.target.value }))
                            }
                            className="rounded border px-2 py-1 text-xs"
                          />
                          <button
                            type="button"
                            disabled={releaseMut.isPending}
                            onClick={() => handleRelease(h.id, h.hold_code)}
                            className="rounded border border-slate-700 px-2.5 py-1 text-xs font-medium text-slate-800 disabled:opacity-50"
                          >
                            Release
                          </button>
                        </div>
                      ) : (
                        <span className="text-xs text-slate-500">
                          {h.released_at ? `Released ${h.released_at}` : '—'}
                        </span>
                      )}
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
        <form onSubmit={handlePlace} className="space-y-3 rounded border bg-white p-4">
          <h2 className="text-lg font-medium">Place Legal Hold</h2>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Hold Code</span>
              <input
                type="text"
                value={holdCode}
                onChange={(e) => setHoldCode(e.target.value)}
                placeholder="LH-2026-001"
                className="w-full rounded border px-3 py-1.5"
                required
              />
            </label>
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Scope Module</span>
              <select
                value={scopeModule}
                onChange={(e) => setScopeModule(e.target.value as PrivacyModuleScope)}
                className="w-full rounded border px-3 py-1.5"
              >
                <option value="vendors">vendors</option>
                <option value="contracts">contracts</option>
                <option value="forms">forms</option>
                <option value="documents">documents</option>
                <option value="all">all</option>
              </select>
            </label>
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Reason Code</span>
              <input
                type="text"
                value={reasonCode}
                onChange={(e) => setReasonCode(e.target.value)}
                className="w-full rounded border px-3 py-1.5"
                required
              />
            </label>
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Subject UUID (optional, not for all)</span>
              <input
                type="text"
                value={scopeSubjectId}
                onChange={(e) => setScopeSubjectId(e.target.value)}
                className="w-full rounded border px-3 py-1.5"
              />
            </label>
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Subject Ref (optional)</span>
              <input
                type="text"
                value={scopeSubjectRef}
                onChange={(e) => setScopeSubjectRef(e.target.value)}
                placeholder="subject:user-1"
                className="w-full rounded border px-3 py-1.5"
              />
            </label>
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Notes (optional)</span>
              <input
                type="text"
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                className="w-full rounded border px-3 py-1.5"
              />
            </label>
            <label className="block text-sm sm:col-span-2">
              <span className="mb-1 block font-medium">Reason</span>
              <textarea
                rows={2}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                className="w-full rounded border px-3 py-1.5"
                required
              />
            </label>
          </div>
          <button
            type="submit"
            disabled={placeMut.isPending}
            className="rounded bg-brand px-4 py-1.5 text-sm font-medium text-white disabled:opacity-50"
          >
            {placeMut.isPending ? 'Placing…' : 'Place Legal Hold'}
          </button>
        </form>
      )}
    </ComplianceLayout>
  )
}
