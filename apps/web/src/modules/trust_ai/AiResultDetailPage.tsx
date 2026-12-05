import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ApiError } from '../../services/api'
import { useAuth } from '../../services/auth'
import { getAiResultDetail, reviewAiResult } from './api'
import { TrustAiLayout } from './TrustAiLayout'
import { AI_TASK_REGISTRY, getTaskLabel, type AiResultDetail, type AiReviewDecision } from './types'

const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

function ReviewPanel({
  detail,
  onSuccess,
}: {
  detail: AiResultDetail
  onSuccess: (msg: string) => void
}) {
  const qc = useQueryClient()
  const isClauseTask = detail.task_key === 'contract_clause_identification'
  const isVendorExtractTask = detail.task_key === 'vendor_document_extraction'
  const firstFinding = detail.findings[0] ?? {}

  const [decision, setDecision] = useState<AiReviewDecision>('accepted')
  const [reason, setReason] = useState('')
  const [applyToRecord, setApplyToRecord] = useState(false)
  const [findingIndex, setFindingIndex] = useState(0)

  const [clauseType, setClauseType] = useState(
    typeof firstFinding.clause_type === 'string' ? firstFinding.clause_type : '',
  )
  const [clauseTitle, setClauseTitle] = useState(
    typeof firstFinding.title === 'string' ? firstFinding.title : '',
  )
  const [clauseBody, setClauseBody] = useState(
    typeof firstFinding.body === 'string' ? firstFinding.body : '',
  )

  const [reqKey, setReqKey] = useState(
    typeof firstFinding.requirement_key === 'string' ? firstFinding.requirement_key : '',
  )
  const [expiresOn, setExpiresOn] = useState(
    typeof firstFinding.expires_on === 'string' ? firstFinding.expires_on : '',
  )

  const [editedSummary, setEditedSummary] = useState(detail.summary ?? '')
  const [formError, setFormError] = useState<string | null>(null)

  const handleFindingChange = (idx: number) => {
    setFindingIndex(idx)
    const f = detail.findings[idx] ?? {}
    if (isClauseTask) {
      setClauseType(typeof f.clause_type === 'string' ? f.clause_type : '')
      setClauseTitle(typeof f.title === 'string' ? f.title : '')
      setClauseBody(typeof f.body === 'string' ? f.body : '')
    }
  }

  const reviewMut = useMutation({
    mutationFn: (payload: Parameters<typeof reviewAiResult>[1]) =>
      reviewAiResult(detail.result_id, payload),
    onSuccess: (res) => {
      setFormError(null)
      onSuccess(`Review recorded (${res.human_review_status}). Apply status: ${res.apply_status}.`)
      void qc.invalidateQueries({ queryKey: ['ai-result', detail.result_id] })
      void qc.invalidateQueries({ queryKey: ['ai-review-queue'] })
      void qc.invalidateQueries({ queryKey: ['ai-jobs'] })
    },
    onError: (err) => {
      if (err instanceof ApiError && err.status === 409) {
        void qc.invalidateQueries({ queryKey: ['ai-result', detail.result_id] })
        void qc.invalidateQueries({ queryKey: ['ai-review-queue'] })
        setFormError(
          'This result may have changed or been reviewed concurrently. Its latest state is being refreshed.',
        )
        return
      }
      setFormError(errText(err))
    },
  })

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault()
    setFormError(null)

    let editedOutput: Record<string, unknown> | undefined
    if (decision === 'edited') {
      if (isClauseTask) {
        if (!clauseType.trim() || !clauseTitle.trim() || !clauseBody.trim()) {
          setFormError('Clause type, title, and body are required when editing.')
          return
        }
        editedOutput = {
          clause_type: clauseType.trim(),
          title: clauseTitle.trim(),
          body: clauseBody.trim(),
        }
      } else if (isVendorExtractTask) {
        if (!reqKey.trim() || !expiresOn.trim()) {
          setFormError('Requirement key and ISO expiry date (YYYY-MM-DD) are required.')
          return
        }
        editedOutput = {
          requirement_key: reqKey.trim(),
          expires_on: expiresOn.trim(),
        }
      } else {
        if (!editedSummary.trim()) {
          setFormError('Updated summary or review note is required when editing.')
          return
        }
        editedOutput = { summary: editedSummary.trim() }
      }
    }

    const shouldApply = detail.apply_supported && decision !== 'rejected' && applyToRecord
    const includeFindingIndex =
      isClauseTask && decision === 'accepted' && shouldApply && detail.findings.length > 0
        ? findingIndex
        : undefined

    reviewMut.mutate({
      decision,
      edited_output: editedOutput,
      reason: reason.trim() || undefined,
      apply_to_record: shouldApply,
      finding_index: includeFindingIndex,
    })
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-4 rounded border bg-white p-4">
      <div>
        <h2 className="text-lg font-medium">Human Review</h2>
        <p className="text-xs text-slate-600">
          Human review records your decision on this advisory output. Reviewing or applying never
          bypasses the owning module&apos;s permissions, status rules, or four-eyes controls.
        </p>
      </div>

      {formError && (
        <p
          role="alert"
          className="rounded border border-red-200 bg-red-50 p-3 text-sm text-red-800"
        >
          {formError}
        </p>
      )}

      <div>
        <label htmlFor="review-decision" className="mb-1 block text-sm font-medium">
          Decision
        </label>
        <select
          id="review-decision"
          value={decision}
          onChange={(e) => {
            const next = e.target.value as AiReviewDecision
            setDecision(next)
            if (next === 'rejected') setApplyToRecord(false)
          }}
          className="w-full max-w-xs rounded border px-2 py-1.5 text-sm"
        >
          <option value="accepted">Accept</option>
          <option value="edited">Edit &amp; Accept</option>
          <option value="rejected">Reject</option>
        </select>
      </div>

      {isClauseTask &&
        detail.findings.length > 1 &&
        (decision === 'accepted' || decision === 'edited') && (
          <div>
            <label htmlFor="clause-finding-index" className="mb-1 block text-sm font-medium">
              Selected Clause Finding
            </label>
            <select
              id="clause-finding-index"
              value={findingIndex}
              onChange={(e) => handleFindingChange(Number(e.target.value))}
              className="w-full rounded border px-2 py-1.5 text-sm"
            >
              {detail.findings.map((f, idx) => (
                <option key={idx} value={idx}>
                  #{idx + 1}: {String(f.title ?? f.clause_type ?? 'Clause finding')}
                </option>
              ))}
            </select>
          </div>
        )}

      {decision === 'edited' && isClauseTask && (
        <div className="space-y-3 rounded border border-slate-200 bg-slate-50 p-3">
          <div>
            <label htmlFor="edit-clause-type" className="mb-1 block text-xs font-medium">
              Clause Type
            </label>
            <input
              id="edit-clause-type"
              type="text"
              value={clauseType}
              onChange={(e) => setClauseType(e.target.value)}
              className="w-full rounded border bg-white px-2 py-1.5 text-sm"
            />
          </div>
          <div>
            <label htmlFor="edit-clause-title" className="mb-1 block text-xs font-medium">
              Clause Title
            </label>
            <input
              id="edit-clause-title"
              type="text"
              value={clauseTitle}
              onChange={(e) => setClauseTitle(e.target.value)}
              className="w-full rounded border bg-white px-2 py-1.5 text-sm"
            />
          </div>
          <div>
            <label htmlFor="edit-clause-body" className="mb-1 block text-xs font-medium">
              Clause Body
            </label>
            <textarea
              id="edit-clause-body"
              rows={4}
              value={clauseBody}
              onChange={(e) => setClauseBody(e.target.value)}
              className="w-full rounded border bg-white px-2 py-1.5 text-sm"
            />
          </div>
        </div>
      )}

      {decision === 'edited' && isVendorExtractTask && (
        <div className="grid grid-cols-1 gap-3 rounded border border-slate-200 bg-slate-50 p-3 sm:grid-cols-2">
          <div>
            <label htmlFor="edit-req-key" className="mb-1 block text-xs font-medium">
              Checklist Requirement Key
            </label>
            <input
              id="edit-req-key"
              type="text"
              value={reqKey}
              onChange={(e) => setReqKey(e.target.value)}
              className="w-full rounded border bg-white px-2 py-1.5 text-sm"
            />
          </div>
          <div>
            <label htmlFor="edit-expires-on" className="mb-1 block text-xs font-medium">
              Expiry Date (YYYY-MM-DD)
            </label>
            <input
              id="edit-expires-on"
              type="date"
              value={expiresOn}
              onChange={(e) => setExpiresOn(e.target.value)}
              className="w-full rounded border bg-white px-2 py-1.5 text-sm"
            />
          </div>
        </div>
      )}

      {decision === 'edited' && !isClauseTask && !isVendorExtractTask && (
        <div className="rounded border border-slate-200 bg-slate-50 p-3">
          <label htmlFor="edit-summary" className="mb-1 block text-xs font-medium">
            {AI_TASK_REGISTRY[detail.task_key]?.has_summary
              ? 'Edited Summary'
              : 'Reviewer Summary / Correction Note'}
          </label>
          <textarea
            id="edit-summary"
            rows={3}
            value={editedSummary}
            onChange={(e) => setEditedSummary(e.target.value)}
            className="w-full rounded border bg-white px-2 py-1.5 text-sm"
          />
        </div>
      )}

      <div>
        <label htmlFor="review-reason" className="mb-1 block text-sm font-medium">
          Reason / Audit Note (optional)
        </label>
        <textarea
          id="review-reason"
          rows={2}
          maxLength={1000}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          className="w-full rounded border px-2 py-1.5 text-sm"
        />
      </div>

      {detail.apply_supported && decision !== 'rejected' && (
        <div className="rounded border border-blue-200 bg-blue-50 p-3 text-sm">
          <label className="flex items-start gap-2">
            <input
              type="checkbox"
              checked={applyToRecord}
              disabled={detail.is_stale}
              onChange={(e) => setApplyToRecord(e.target.checked)}
              className="mt-1"
            />
            <span>
              <strong>Apply accepted output to owning record</strong>
              <span className="block text-xs text-slate-700">
                Requires owning-module write/verify permissions and is blocked if the underlying
                record or document has changed since analysis.
              </span>
            </span>
          </label>
        </div>
      )}

      <button
        type="submit"
        disabled={reviewMut.isPending}
        className="bg-brand rounded px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
      >
        {reviewMut.isPending ? 'Submitting review…' : 'Submit review'}
      </button>
    </form>
  )
}

export function AiResultDetailPage() {
  const { resultId } = useParams<{ resultId: string }>()
  const { can, state } = useAuth()
  const isExternal = state.status === 'authenticated' && state.me.roles.includes('external_vendor')
  const canReview = can('ai.result.review') && !isExternal

  const [successMsg, setSuccessMsg] = useState<string | null>(null)

  const detailQuery = useQuery({
    queryKey: ['ai-result', resultId],
    queryFn: () => getAiResultDetail(resultId!),
    enabled: Boolean(resultId) && canReview,
  })

  if (!canReview) {
    return (
      <TrustAiLayout title="Trust AI — Result Detail">
        <p role="alert" className="rounded border bg-white p-4 text-sm text-slate-700">
          You do not have permission to view AI result details.
        </p>
      </TrustAiLayout>
    )
  }

  const d = detailQuery.data

  return (
    <TrustAiLayout title="Trust AI — Result Detail">
      <div className="text-sm">
        <Link to="/ai-review/queue" className="text-brand underline">
          ← Back to Review Queue
        </Link>
      </div>

      {detailQuery.isPending && <p className="text-sm text-slate-600">Loading result details…</p>}
      {detailQuery.isError && (
        <p
          role="alert"
          className="rounded border border-red-200 bg-red-50 p-3 text-sm text-red-800"
        >
          {errText(detailQuery.error)}
        </p>
      )}

      {successMsg && (
        <p
          role="status"
          aria-live="polite"
          className="rounded border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-900"
        >
          {successMsg}
        </p>
      )}

      {d && (
        <div className="space-y-4">
          <div className="rounded border bg-white p-4">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <h2 className="text-lg font-semibold">{getTaskLabel(d.task_key)}</h2>
                <p className="text-xs text-slate-500">
                  {d.task_key} · {d.subject_module} ({d.subject_kind}: {d.subject_id})
                </p>
              </div>
              <div className="flex flex-wrap gap-2 text-xs">
                <span className="rounded bg-slate-200 px-2 py-0.5">
                  Validation: {d.validation_status}
                </span>
                <span className="rounded bg-slate-200 px-2 py-0.5">
                  Review: {d.human_review_status}
                </span>
                <span className="rounded bg-slate-200 px-2 py-0.5">
                  Apply: {d.apply_supported ? d.apply_status : 'advisory_only'}
                </span>
              </div>
            </div>

            <div className="mt-3 rounded border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
              <strong>Advisory Signal: {(d.confidence * 100).toFixed(0)}%</strong> —{' '}
              {d.confidence_advisory_note}
            </div>

            {d.is_stale && (
              <div
                role="alert"
                className="mt-3 rounded border border-red-300 bg-red-50 p-3 text-sm text-red-900"
              >
                <strong>Stale Result Warning:</strong>{' '}
                {d.stale_reason ?? 'Underlying subject or source document changed since analysis.'}{' '}
                Review and apply actions are disabled for stale results.
              </div>
            )}

            {(d.validation_status === 'invalid' || d.human_review_status === 'not_required') && (
              <div className="mt-3 rounded border border-slate-300 bg-slate-100 p-3 text-sm text-slate-800">
                <strong>Read-only diagnostic view:</strong> This result is{' '}
                <code>{d.validation_status}</code> / <code>{d.human_review_status}</code> and cannot
                be reviewed or applied.
              </div>
            )}
          </div>

          {d.summary && (
            <div className="rounded border bg-white p-4">
              <h3 className="mb-1 font-medium">Summary</h3>
              <p className="text-sm whitespace-pre-wrap text-slate-800">{d.summary}</p>
            </div>
          )}

          <div className="rounded border bg-white p-4">
            <h3 className="mb-2 font-medium">Findings ({d.findings.length})</h3>
            {d.findings.length === 0 ? (
              <p className="text-sm text-slate-600">No structured findings reported.</p>
            ) : (
              <ul className="space-y-2">
                {d.findings.map((finding, idx) => (
                  <li key={idx} className="rounded border border-slate-200 bg-slate-50 p-3 text-sm">
                    <div className="mb-1 flex flex-wrap gap-2 text-xs font-medium text-slate-700">
                      <span>Finding #{idx + 1}</span>
                      {typeof finding.kind === 'string' && (
                        <span className="rounded bg-slate-200 px-1.5 py-0.5">{finding.kind}</span>
                      )}
                      {typeof finding.severity === 'string' && (
                        <span className="rounded bg-slate-200 px-1.5 py-0.5">
                          severity: {finding.severity}
                        </span>
                      )}
                    </div>
                    <dl className="grid grid-cols-1 gap-1 text-xs sm:grid-cols-2">
                      {Object.entries(finding)
                        .filter(
                          ([k, v]) =>
                            k !== 'kind' && k !== 'severity' && v !== null && v !== undefined,
                        )
                        .map(([k, v]) => (
                          <div key={k} className="sm:col-span-2">
                            <dt className="inline font-medium text-slate-600">{k}: </dt>
                            <dd className="inline whitespace-pre-wrap text-slate-900">
                              {typeof v === 'object' ? JSON.stringify(v) : String(v)}
                            </dd>
                          </div>
                        ))}
                    </dl>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="rounded border bg-white p-4">
            <h3 className="mb-2 font-medium">Evidence Citations ({d.citations.length})</h3>
            {d.citations.length === 0 ? (
              <p className="text-sm text-slate-600">No document citations attached.</p>
            ) : (
              <ul className="space-y-2 text-sm">
                {d.citations.map((cit, idx) => (
                  <li key={idx} className="rounded border border-slate-200 p-2 text-xs">
                    <div>
                      <strong>Document:</strong> {cit.source_document_id ?? '—'}
                      {cit.page_no !== undefined && ` · Page ${cit.page_no}`}
                      {cit.chunk_id && ` · Chunk ${cit.chunk_id}`}
                    </div>
                    {cit.excerpt && (
                      <p className="mt-1 whitespace-pre-wrap text-slate-700">{cit.excerpt}</p>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="rounded border bg-white p-4">
            <h3 className="mb-2 font-medium">Safe Provenance</h3>
            <dl className="grid grid-cols-1 gap-2 text-xs sm:grid-cols-2">
              <div>
                <dt className="text-slate-500">Provider / Model</dt>
                <dd className="font-medium">
                  {d.provenance.provider_id ?? '—'} / {d.provenance.model_id ?? '—'} (
                  {d.provenance.model_version ?? '—'})
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Routing Decision</dt>
                <dd className="font-medium">{d.provenance.routing_decision ?? '—'}</dd>
              </div>
              <div>
                <dt className="text-slate-500">Prompt Template</dt>
                <dd className="font-medium">
                  {d.provenance.prompt_template_id ?? '—'} (v
                  {d.provenance.prompt_template_version ?? '—'})
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Prompt Body Hash</dt>
                <dd className="truncate font-mono">{d.provenance.prompt_body_hash ?? '—'}</dd>
              </div>
              {d.provenance.redactions && Object.keys(d.provenance.redactions).length > 0 && (
                <div className="sm:col-span-2">
                  <dt className="text-slate-500">Cloud Redactions Applied</dt>
                  <dd className="font-medium">
                    {Object.entries(d.provenance.redactions)
                      .map(([k, count]) => `${k}: ${count}`)
                      .join(', ')}
                  </dd>
                </div>
              )}
            </dl>
          </div>

          <div className="rounded border bg-white p-4">
            <h3 className="mb-2 font-medium">Review History ({d.reviews.length})</h3>
            {d.reviews.length === 0 ? (
              <p className="text-sm text-slate-600">No human reviews recorded yet.</p>
            ) : (
              <ul className="space-y-2 text-sm">
                {d.reviews.map((rv) => (
                  <li key={rv.id} className="rounded border border-slate-200 p-2 text-xs">
                    <div className="font-medium">
                      {rv.decision} · Reviewer {rv.reviewer_id} ·{' '}
                      {new Date(rv.reviewed_at).toLocaleString()}
                    </div>
                    {rv.reason && <p className="mt-1 text-slate-700">Reason: {rv.reason}</p>}
                  </li>
                ))}
              </ul>
            )}
          </div>

          {d.validation_status === 'valid' &&
            d.human_review_status === 'pending' &&
            !d.is_stale && <ReviewPanel detail={d} onSuccess={setSuccessMsg} />}
        </div>
      )}
    </TrustAiLayout>
  )
}
