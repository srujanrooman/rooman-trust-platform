import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { ApiError } from '../../services/api'
import { useAuth } from '../../services/auth'
import {
  listControlEvidence,
  listRequestEvidence,
  registerControlEvidence,
  registerRequestEvidence,
  verifyEvidenceItem,
} from './api'
import type { EvidenceItem, EvidenceType } from './types'

const MAX_UPLOAD_BYTES = 10_485_760

const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

function scanBadgeCls(scanStatus: string): string {
  switch (scanStatus) {
    case 'clean':
      return 'bg-emerald-100 text-emerald-800'
    case 'quarantined':
    case 'rejected':
      return 'bg-red-100 text-red-800'
    case 'pending':
      return 'bg-amber-100 text-amber-800'
    default:
      return 'bg-slate-100 text-slate-700'
  }
}

export function EvidenceSection({
  target,
  canRegister,
}: {
  target: { kind: 'control'; id: string } | { kind: 'request'; id: string }
  canRegister: boolean
}) {
  const { can } = useAuth()
  const qc = useQueryClient()
  const canVerify = can('privacy.evidence.manage')

  const [title, setTitle] = useState('')
  const [evidenceType, setEvidenceType] = useState<EvidenceType>('uploaded_file')
  const [externalRef, setExternalRef] = useState('')
  const [validUntil, setValidUntil] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [formError, setFormError] = useState<string | null>(null)
  const [feedback, setFeedback] = useState<string | null>(null)
  const [verifyNotesById, setVerifyNotesById] = useState<Record<string, string>>({})

  const queryKey = ['privacy-evidence', target.kind, target.id]

  const evidenceQuery = useQuery({
    queryKey,
    queryFn: () =>
      target.kind === 'control'
        ? listControlEvidence(target.id, { limit: 100 })
        : listRequestEvidence(target.id, { limit: 100 }),
  })

  const registerMut = useMutation({
    mutationFn: (
      payload:
        | FormData
        | {
            title: string
            evidence_type: EvidenceType
            external_ref?: string | null
            valid_until?: string | null
          },
    ) =>
      target.kind === 'control'
        ? registerControlEvidence(target.id, payload)
        : registerRequestEvidence(target.id, payload),
    onSuccess: (created) => {
      setTitle('')
      setExternalRef('')
      setValidUntil('')
      setFile(null)
      setFormError(null)
      setFeedback(`Registered evidence "${created.title}" (${created.scan_status}).`)
      void qc.invalidateQueries({ queryKey })
    },
  })

  const verifyMut = useMutation({
    mutationFn: ({ evidenceId, notes }: { evidenceId: string; notes?: string }) =>
      verifyEvidenceItem(evidenceId, { verification_notes: notes || null }),
    onSuccess: (updated) => {
      setFeedback(`Verified evidence "${updated.title}".`)
      void qc.invalidateQueries({ queryKey })
    },
  })

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault()
    setFormError(null)
    setFeedback(null)

    const cleanTitle = title.trim()
    if (!cleanTitle) {
      setFormError('Title is required.')
      return
    }

    if (evidenceType === 'uploaded_file') {
      if (!file) {
        setFormError('Please select a file to upload.')
        return
      }
      if (file.size > MAX_UPLOAD_BYTES) {
        setFormError('File exceeds the 10 MiB upload limit.')
        return
      }
      const fd = new FormData()
      fd.append('title', cleanTitle)
      fd.append('evidence_type', 'uploaded_file')
      if (validUntil.trim()) fd.append('valid_until', validUntil.trim())
      fd.append('file', file)
      registerMut.mutate(fd)
      return
    }

    if (evidenceType === 'external_reference' && !externalRef.trim()) {
      setFormError('External reference URL/URI is required for external_reference.')
      return
    }

    registerMut.mutate({
      title: cleanTitle,
      evidence_type: evidenceType,
      external_ref: externalRef.trim() || null,
      valid_until: validUntil.trim() || null,
    })
  }

  const handleVerify = (item: EvidenceItem) => {
    if (
      !window.confirm(`Verify evidence "${item.title}"? This is recorded as a human-only action.`)
    ) {
      return
    }
    setFeedback(null)
    verifyMut.mutate({ evidenceId: item.id, notes: verifyNotesById[item.id]?.trim() })
  }

  const items = evidenceQuery.data?.items ?? []

  return (
    <div className="space-y-4 rounded border bg-white p-4">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-medium">Evidence ({items.length} loaded)</h2>
      </div>

      {feedback && (
        <p
          role="status"
          className="rounded border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800"
        >
          {feedback}
        </p>
      )}

      {(registerMut.isError || verifyMut.isError || evidenceQuery.isError) && (
        <p
          role="alert"
          className="rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800"
        >
          {errText(registerMut.error ?? verifyMut.error ?? evidenceQuery.error)}
        </p>
      )}

      {evidenceQuery.isPending ? (
        <p aria-live="polite" className="text-sm text-slate-600">
          Loading evidence…
        </p>
      ) : items.length === 0 ? (
        <p className="text-sm text-slate-600">No evidence items registered yet.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-sm">
            <thead>
              <tr className="border-b text-slate-600">
                <th className="py-2 pr-3">Title</th>
                <th className="py-2 pr-3">Type</th>
                <th className="py-2 pr-3">Scan</th>
                <th className="py-2 pr-3">Status</th>
                <th className="py-2 pr-3">Ref / File</th>
                <th className="py-2">Actions</th>
              </tr>
            </thead>
            <tbody>
              {items.map((ev) => {
                const eligibleForVerify =
                  canVerify &&
                  (ev.status === 'draft' || ev.status === 'collected') &&
                  (ev.evidence_type !== 'uploaded_file' ||
                    (ev.scan_status === 'clean' && Boolean(ev.sha256)))
                return (
                  <tr key={ev.id} className="border-b last:border-b-0">
                    <td className="py-2 pr-3 font-medium">
                      <div>{ev.title}</div>
                      <div className="font-mono text-xs text-slate-500">evidence:{ev.id}</div>
                    </td>
                    <td className="py-2 pr-3">{ev.evidence_type}</td>
                    <td className="py-2 pr-3">
                      <span
                        className={`inline-block rounded px-2 py-0.5 text-xs font-medium ${scanBadgeCls(ev.scan_status)}`}
                      >
                        {ev.scan_status}
                      </span>
                    </td>
                    <td className="py-2 pr-3">{ev.status}</td>
                    <td className="py-2 pr-3 text-xs text-slate-600">
                      {ev.file_name ?? ev.external_ref ?? '—'}
                    </td>
                    <td className="py-2">
                      {eligibleForVerify ? (
                        <div className="flex flex-wrap items-center gap-2">
                          <input
                            type="text"
                            aria-label={`Verification notes for ${ev.title}`}
                            placeholder="Verification notes"
                            value={verifyNotesById[ev.id] ?? ''}
                            onChange={(e) =>
                              setVerifyNotesById((prev) => ({ ...prev, [ev.id]: e.target.value }))
                            }
                            className="rounded border px-2 py-1 text-xs"
                          />
                          <button
                            type="button"
                            disabled={verifyMut.isPending}
                            onClick={() => handleVerify(ev)}
                            className="rounded bg-brand px-2.5 py-1 text-xs font-medium text-white disabled:opacity-50"
                          >
                            Verify
                          </button>
                        </div>
                      ) : (
                        <span className="text-xs text-slate-500">
                          {ev.status === 'verified' ? 'Verified' : '—'}
                        </span>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}

      {canRegister && (
        <form onSubmit={handleSubmit} className="space-y-3 border-t pt-4">
          <h3 className="text-sm font-semibold">Register Evidence</h3>
          {formError && (
            <p role="alert" className="text-sm text-red-700">
              {formError}
            </p>
          )}
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Evidence Title</span>
              <input
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                className="w-full rounded border px-3 py-1.5"
                required
              />
            </label>
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Evidence Type</span>
              <select
                value={evidenceType}
                onChange={(e) => setEvidenceType(e.target.value as EvidenceType)}
                className="w-full rounded border px-3 py-1.5"
              >
                <option value="uploaded_file">Uploaded file (max 10 MiB)</option>
                <option value="external_reference">External reference</option>
                <option value="system_attestation">System attestation</option>
              </select>
            </label>
            {evidenceType === 'uploaded_file' ? (
              <label className="block text-sm">
                <span className="mb-1 block font-medium">Evidence File</span>
                <input
                  key="evidence-file-input"
                  type="file"
                  onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                  className="w-full rounded border px-2 py-1 text-sm"
                />
              </label>
            ) : (
              <label className="block text-sm">
                <span className="mb-1 block font-medium">
                  External Reference (optional for attestation)
                </span>
                <input
                  key="external-ref-input"
                  type="text"
                  value={externalRef}
                  onChange={(e) => setExternalRef(e.target.value)}
                  placeholder="https://... or trust-object://..."
                  className="w-full rounded border px-3 py-1.5"
                />
              </label>
            )}
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Valid Until (optional)</span>
              <input
                type="date"
                value={validUntil}
                onChange={(e) => setValidUntil(e.target.value)}
                className="w-full rounded border px-3 py-1.5"
              />
            </label>
          </div>
          <button
            type="submit"
            disabled={registerMut.isPending}
            className="rounded bg-brand px-4 py-1.5 text-sm font-medium text-white disabled:opacity-50"
          >
            {registerMut.isPending ? 'Submitting…' : 'Register Evidence'}
          </button>
        </form>
      )}
    </div>
  )
}
