import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ApiError } from '../../services/api'
import { useAuth } from '../../services/auth'
import { getControl, updateControl } from './api'
import { ComplianceLayout } from './ComplianceLayout'
import { EvidenceSection } from './EvidenceSection'
import type { ControlStatus } from './types'

const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

export function ControlDetailPage() {
  const { id = '' } = useParams<{ id: string }>()
  const { can } = useAuth()
  const qc = useQueryClient()
  const canManage = can('privacy.evidence.manage')

  const [titleDraft, setTitleDraft] = useState<string | null>(null)
  const [descDraft, setDescDraft] = useState<string | null>(null)
  const [statusDraft, setStatusDraft] = useState<ControlStatus | null>(null)
  const [feedback, setFeedback] = useState<string | null>(null)

  const queryKey = ['privacy-control', id]
  const ctrlQuery = useQuery({
    queryKey,
    queryFn: () => getControl(id),
    enabled: Boolean(id),
  })

  const updateMut = useMutation({
    mutationFn: () => {
      const ctrl = ctrlQuery.data
      if (!ctrl) throw new Error('Control not loaded')
      return updateControl(id, {
        title: (titleDraft ?? ctrl.title).trim(),
        description: (descDraft ?? ctrl.description).trim(),
        status: statusDraft ?? ctrl.status,
      })
    },
    onSuccess: (updated) => {
      setTitleDraft(null)
      setDescDraft(null)
      setStatusDraft(null)
      setFeedback(`Updated control ${updated.control_code}.`)
      void qc.invalidateQueries({ queryKey })
      void qc.invalidateQueries({ queryKey: ['privacy-controls'] })
    },
  })

  const ctrl = ctrlQuery.data

  const handleSave = (e: FormEvent) => {
    e.preventDefault()
    setFeedback(null)
    updateMut.mutate()
  }

  return (
    <ComplianceLayout title={ctrl ? `Control ${ctrl.control_code}` : 'Control Detail'}>
      <div className="text-sm">
        <Link to="/compliance/controls" className="text-brand underline">
          ← Back to Controls
        </Link>
      </div>

      {feedback && (
        <p
          role="status"
          className="rounded border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800"
        >
          {feedback}
        </p>
      )}
      {(ctrlQuery.isError || updateMut.isError) && (
        <p
          role="alert"
          className="rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800"
        >
          {errText(ctrlQuery.error ?? updateMut.error)}
        </p>
      )}

      {ctrlQuery.isPending ? (
        <p aria-live="polite" className="text-sm text-slate-600">
          Loading control…
        </p>
      ) : !ctrl ? (
        <p className="text-sm text-slate-600">Control not found.</p>
      ) : (
        <div className="space-y-4">
          <div className="rounded border bg-white p-4 text-sm">
            <div className="mb-2 flex flex-wrap gap-4">
              <div>
                <span className="font-medium text-slate-600">Framework:</span> {ctrl.framework}
              </div>
              <div>
                <span className="font-medium text-slate-600">Status:</span> {ctrl.status}
              </div>
            </div>
            <p className="font-medium">{ctrl.title}</p>
            <p className="mt-1 text-slate-700">{ctrl.description}</p>
          </div>

          {canManage && (
            <form onSubmit={handleSave} className="space-y-3 rounded border bg-white p-4">
              <h2 className="text-base font-medium">Update Control</h2>
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="block text-sm">
                  <span className="mb-1 block font-medium">Title</span>
                  <input
                    type="text"
                    value={titleDraft ?? ctrl.title}
                    onChange={(e) => setTitleDraft(e.target.value)}
                    className="w-full rounded border px-3 py-1.5"
                    required
                  />
                </label>
                <label className="block text-sm">
                  <span className="mb-1 block font-medium">Status</span>
                  <select
                    value={statusDraft ?? ctrl.status}
                    onChange={(e) => setStatusDraft(e.target.value as ControlStatus)}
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
                    value={descDraft ?? ctrl.description}
                    onChange={(e) => setDescDraft(e.target.value)}
                    className="w-full rounded border px-3 py-1.5"
                    required
                  />
                </label>
              </div>
              <button
                type="submit"
                disabled={updateMut.isPending}
                className="rounded bg-brand px-4 py-1.5 text-sm font-medium text-white disabled:opacity-50"
              >
                {updateMut.isPending ? 'Saving…' : 'Save Control'}
              </button>
            </form>
          )}

          <EvidenceSection target={{ kind: 'control', id }} canRegister={canManage} />
        </div>
      )}
    </ComplianceLayout>
  )
}
