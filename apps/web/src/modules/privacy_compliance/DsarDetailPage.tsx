import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ApiError, postJson } from '../../services/api'
import { useAuth } from '../../services/auth'
import {
  closePrivacyRequest,
  completePrivacyRequest,
  getPrivacyRequest,
  rejectPrivacyRequest,
  startPrivacyRequest,
  verifyRequestIdentity,
} from './api'
import { ComplianceLayout } from './ComplianceLayout'
import { EvidenceSection } from './EvidenceSection'
import { DSAR_REASON_CODES, type DsarReasonCode } from './types'

const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

export function DsarDetailPage() {
  const { id = '' } = useParams<{ id: string }>()
  const { can } = useAuth()
  const qc = useQueryClient()

  const canManage = can('privacy.request.manage')
  const canRegisterEvidence = can('privacy.request.manage') || can('privacy.evidence.manage')

  const [verificationMethod, setVerificationMethod] = useState('signed_request')
  const [verificationNotes, setVerificationNotes] = useState('')
  const [rejectReasonCode, setRejectReasonCode] = useState<DsarReasonCode>('IDENTITY_UNVERIFIED')
  const [rejectOutcomeReason, setRejectOutcomeReason] = useState('')
  const [completeOutcome, setCompleteOutcome] = useState<'fulfilled' | 'partially_fulfilled'>(
    'fulfilled',
  )
  const [fulfilmentRef, setFulfilmentRef] = useState('')
  const [modulesCovered, setModulesCovered] = useState('forms')
  const [actionTaken, setActionTaken] = useState('manual_export')
  const [recordCount, setRecordCount] = useState('1')
  const [manualTicketRef, setManualTicketRef] = useState('')
  const [completeReason, setCompleteReason] = useState('')
  const [completeReasonCode, setCompleteReasonCode] = useState<'' | DsarReasonCode>('')
  const [feedback, setFeedback] = useState<string | null>(null)

  const searchPlan = useMutation({
    mutationFn: () =>
      postJson<{ plan: { id: string } | null; existing_plan_id: string | null; message: string }>(
        '/api/v1/ai/agents/dsar-search/propose',
        { request_id: id },
      ),
  })

  const queryKey = ['privacy-request', id]
  const reqQuery = useQuery({
    queryKey,
    queryFn: () => getPrivacyRequest(id),
    enabled: Boolean(id),
  })

  const refresh = () => {
    void qc.invalidateQueries({ queryKey })
    void qc.invalidateQueries({ queryKey: ['privacy-requests'] })
  }

  const verifyMut = useMutation({
    mutationFn: () =>
      verifyRequestIdentity(id, {
        verification_method: verificationMethod,
        verification_notes: verificationNotes.trim() || null,
      }),
    onSuccess: () => {
      setFeedback('Identity verified.')
      refresh()
    },
  })

  const startMut = useMutation({
    mutationFn: () => startPrivacyRequest(id),
    onSuccess: () => {
      setFeedback('DSAR moved to in_progress.')
      refresh()
    },
  })

  const rejectMut = useMutation({
    mutationFn: () =>
      rejectPrivacyRequest(id, {
        reason_code: rejectReasonCode,
        outcome_reason: rejectOutcomeReason.trim(),
      }),
    onSuccess: () => {
      setFeedback('DSAR rejected.')
      refresh()
    },
  })

  const completeMut = useMutation({
    mutationFn: () => {
      const modules = modulesCovered
        .split(',')
        .map((m) => m.trim())
        .filter(Boolean)
      const count = Number.parseInt(recordCount, 10)
      return completePrivacyRequest(id, {
        outcome: completeOutcome,
        fulfilment_evidence_ref: fulfilmentRef.trim(),
        fulfilment_scope_json: {
          mode: 'manual_documented',
          modules_covered: modules,
          actions_recorded: modules.map((m) => ({
            module: m,
            action_taken: actionTaken.trim() || 'manual_action',
            record_count: Number.isFinite(count) ? count : 0,
            manual_ticket_ref: manualTicketRef.trim() || 'MANUAL-1',
          })),
          hold_checked: true,
          blocking_hold_ids: reqQuery.data?.blocking_hold_ids ?? [],
        },
        outcome_reason: completeReason.trim() || null,
        reason_code: completeReasonCode || null,
      })
    },
    onSuccess: (updated) => {
      setFeedback(`DSAR marked ${updated.status}.`)
      refresh()
    },
  })

  const closeMut = useMutation({
    mutationFn: () => closePrivacyRequest(id),
    onSuccess: (updated) => {
      setFeedback(`DSAR closed (${updated.closed_outcome ?? 'closed'}).`)
      refresh()
    },
  })

  const activeError =
    reqQuery.error ??
    verifyMut.error ??
    startMut.error ??
    rejectMut.error ??
    completeMut.error ??
    closeMut.error

  const req = reqQuery.data

  const handleVerify = (e: FormEvent) => {
    e.preventDefault()
    if (!window.confirm('Confirm data-subject identity verification? (Human-only action)')) return
    setFeedback(null)
    verifyMut.mutate()
  }

  const handleReject = (e: FormEvent) => {
    e.preventDefault()
    if (!window.confirm('Reject this DSAR? This terminal outcome is audited.')) return
    setFeedback(null)
    rejectMut.mutate()
  }

  const handleComplete = (e: FormEvent) => {
    e.preventDefault()
    if (!window.confirm(`Mark DSAR as ${completeOutcome} using manual_documented fulfilment?`)) {
      return
    }
    setFeedback(null)
    completeMut.mutate()
  }

  const handleClose = () => {
    if (!window.confirm('Close this DSAR? Closed requests cannot be reopened.')) return
    setFeedback(null)
    closeMut.mutate()
  }

  return (
    <ComplianceLayout title={req ? `DSAR ${req.request_number}` : 'DSAR Detail'}>
      <div className="text-sm">
        <Link to="/compliance" className="text-brand underline">
          ← Back to DSARs
        </Link>
      </div>

      {can('ai.plan.create') ? (
        <div className="text-sm">
          <button type="button" disabled={searchPlan.isPending} onClick={() => searchPlan.mutate()}>
            Propose search plan (AI)
          </button>
          {searchPlan.data ? (
            <p role="status" className="text-slate-600">
              {searchPlan.data.message}{' '}
              {searchPlan.data.plan || searchPlan.data.existing_plan_id ? (
                <Link className="underline" to="/ai-review/plans">
                  Review it in Action Plans
                </Link>
              ) : null}
            </p>
          ) : null}
          {searchPlan.isError ? (
            <p role="alert">
              {searchPlan.error instanceof ApiError ? searchPlan.error.message : 'Request failed'}
            </p>
          ) : null}
        </div>
      ) : null}

      {feedback && (
        <p
          role="status"
          className="rounded border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800"
        >
          {feedback}
        </p>
      )}

      {activeError && (
        <p
          role="alert"
          className="rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800"
        >
          {errText(activeError)}
        </p>
      )}

      {reqQuery.isPending ? (
        <p aria-live="polite" className="text-sm text-slate-600">
          Loading DSAR details…
        </p>
      ) : !req ? (
        <p className="text-sm text-slate-600">DSAR not found.</p>
      ) : (
        <div className="space-y-4">
          <div className="grid gap-3 rounded border bg-white p-4 text-sm sm:grid-cols-2">
            <div>
              <span className="font-medium text-slate-600">Status:</span> {req.status}
            </div>
            <div>
              <span className="font-medium text-slate-600">Kind:</span> {req.kind}
            </div>
            <div>
              <span className="font-medium text-slate-600">Subject Ref:</span>{' '}
              <span className="font-mono text-xs">{req.subject_ref}</span>
            </div>
            <div>
              <span className="font-medium text-slate-600">Subject Email:</span>{' '}
              {req.subject_email ?? '—'}
            </div>
            <div>
              <span className="font-medium text-slate-600">Verification Method:</span>{' '}
              {req.verification_method ?? '—'}
            </div>
            <div>
              <span className="font-medium text-slate-600">Fulfilment Evidence:</span>{' '}
              {req.fulfilment_evidence_ref ?? '—'}
            </div>
            {req.legal_hold_blocked && (
              <div className="sm:col-span-2">
                <span className="rounded bg-red-100 px-2 py-0.5 text-xs font-medium text-red-800">
                  blocked_by_hold
                </span>{' '}
                Blocking holds: {req.blocking_hold_ids.join(', ')}
              </div>
            )}
            {req.closed_outcome && (
              <div className="sm:col-span-2">
                <span className="font-medium text-slate-600">Closed Outcome:</span>{' '}
                {req.closed_outcome}
              </div>
            )}
          </div>

          {canManage && req.status === 'received' && (
            <form onSubmit={handleVerify} className="space-y-3 rounded border bg-white p-4">
              <h2 className="text-base font-medium">Verify Identity (Human-Only)</h2>
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="block text-sm">
                  <span className="mb-1 block font-medium">Verification Method</span>
                  <select
                    value={verificationMethod}
                    onChange={(e) => setVerificationMethod(e.target.value)}
                    className="w-full rounded border px-3 py-1.5"
                  >
                    <option value="signed_request">signed_request</option>
                    <option value="id_document_checked">id_document_checked</option>
                    <option value="account_ownership_confirmed">account_ownership_confirmed</option>
                  </select>
                </label>
                <label className="block text-sm">
                  <span className="mb-1 block font-medium">Verification Notes</span>
                  <input
                    type="text"
                    value={verificationNotes}
                    onChange={(e) => setVerificationNotes(e.target.value)}
                    className="w-full rounded border px-3 py-1.5"
                  />
                </label>
              </div>
              <button
                type="submit"
                disabled={verifyMut.isPending}
                className="rounded bg-brand px-4 py-1.5 text-sm font-medium text-white disabled:opacity-50"
              >
                Verify Identity
              </button>
            </form>
          )}

          {canManage && req.status === 'identity_verified' && (
            <div className="rounded border bg-white p-4">
              <button
                type="button"
                disabled={startMut.isPending}
                onClick={() => startMut.mutate()}
                className="rounded bg-brand px-4 py-1.5 text-sm font-medium text-white disabled:opacity-50"
              >
                Start Processing
              </button>
            </div>
          )}

          {canManage && req.status === 'in_progress' && (
            <form onSubmit={handleComplete} className="space-y-3 rounded border bg-white p-4">
              <h2 className="text-base font-medium">
                Complete DSAR (manual_documented, Human-Only)
              </h2>
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="block text-sm">
                  <span className="mb-1 block font-medium">Outcome</span>
                  <select
                    value={completeOutcome}
                    onChange={(e) =>
                      setCompleteOutcome(e.target.value as 'fulfilled' | 'partially_fulfilled')
                    }
                    className="w-full rounded border px-3 py-1.5"
                  >
                    <option value="fulfilled">fulfilled</option>
                    <option value="partially_fulfilled">partially_fulfilled</option>
                  </select>
                </label>
                <label className="block text-sm">
                  <span className="mb-1 block font-medium">Fulfilment Evidence Ref</span>
                  <input
                    type="text"
                    value={fulfilmentRef}
                    onChange={(e) => setFulfilmentRef(e.target.value)}
                    placeholder="evidence:<uuid>"
                    className="w-full rounded border px-3 py-1.5"
                    required
                  />
                </label>
                <label className="block text-sm">
                  <span className="mb-1 block font-medium">Modules Covered (comma-separated)</span>
                  <input
                    type="text"
                    value={modulesCovered}
                    onChange={(e) => setModulesCovered(e.target.value)}
                    className="w-full rounded border px-3 py-1.5"
                    required
                  />
                </label>
                <label className="block text-sm">
                  <span className="mb-1 block font-medium">Action Taken</span>
                  <input
                    type="text"
                    value={actionTaken}
                    onChange={(e) => setActionTaken(e.target.value)}
                    className="w-full rounded border px-3 py-1.5"
                    required
                  />
                </label>
                <label className="block text-sm">
                  <span className="mb-1 block font-medium">Record Count</span>
                  <input
                    type="number"
                    min={0}
                    value={recordCount}
                    onChange={(e) => setRecordCount(e.target.value)}
                    className="w-full rounded border px-3 py-1.5"
                  />
                </label>
                <label className="block text-sm">
                  <span className="mb-1 block font-medium">Manual Ticket Ref</span>
                  <input
                    type="text"
                    value={manualTicketRef}
                    onChange={(e) => setManualTicketRef(e.target.value)}
                    placeholder="TICKET-101"
                    className="w-full rounded border px-3 py-1.5"
                  />
                </label>
                <label className="block text-sm">
                  <span className="mb-1 block font-medium">
                    Outcome Reason (required if partial)
                  </span>
                  <input
                    type="text"
                    value={completeReason}
                    onChange={(e) => setCompleteReason(e.target.value)}
                    className="w-full rounded border px-3 py-1.5"
                  />
                </label>
                <label className="block text-sm">
                  <span className="mb-1 block font-medium">Reason Code (optional)</span>
                  <select
                    value={completeReasonCode}
                    onChange={(e) => setCompleteReasonCode(e.target.value as '' | DsarReasonCode)}
                    className="w-full rounded border px-3 py-1.5"
                  >
                    <option value="">None</option>
                    {DSAR_REASON_CODES.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <button
                type="submit"
                disabled={completeMut.isPending}
                className="rounded bg-brand px-4 py-1.5 text-sm font-medium text-white disabled:opacity-50"
              >
                Complete DSAR
              </button>
            </form>
          )}

          {canManage &&
            (req.status === 'received' ||
              req.status === 'identity_verified' ||
              req.status === 'in_progress') && (
              <form onSubmit={handleReject} className="space-y-3 rounded border bg-white p-4">
                <h2 className="text-base font-medium">Reject DSAR (Human-Only)</h2>
                <div className="grid gap-3 sm:grid-cols-2">
                  <label className="block text-sm">
                    <span className="mb-1 block font-medium">Reason Code</span>
                    <select
                      value={rejectReasonCode}
                      onChange={(e) => setRejectReasonCode(e.target.value as DsarReasonCode)}
                      className="w-full rounded border px-3 py-1.5"
                    >
                      {DSAR_REASON_CODES.map((c) => (
                        <option key={c} value={c}>
                          {c}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="block text-sm">
                    <span className="mb-1 block font-medium">Outcome Reason</span>
                    <input
                      type="text"
                      value={rejectOutcomeReason}
                      onChange={(e) => setRejectOutcomeReason(e.target.value)}
                      className="w-full rounded border px-3 py-1.5"
                      required
                    />
                  </label>
                </div>
                <button
                  type="submit"
                  disabled={rejectMut.isPending}
                  className="rounded border border-red-600 px-4 py-1.5 text-sm font-medium text-red-700 disabled:opacity-50"
                >
                  Reject DSAR
                </button>
              </form>
            )}

          {canManage &&
            (req.status === 'fulfilled' ||
              req.status === 'partially_fulfilled' ||
              req.status === 'rejected') && (
              <div className="rounded border bg-white p-4">
                <button
                  type="button"
                  disabled={closeMut.isPending}
                  onClick={handleClose}
                  className="rounded bg-slate-800 px-4 py-1.5 text-sm font-medium text-white disabled:opacity-50"
                >
                  Close DSAR
                </button>
              </div>
            )}

          <EvidenceSection target={{ kind: 'request', id }} canRegister={canRegisterEvidence} />
        </div>
      )}
    </ComplianceLayout>
  )
}
