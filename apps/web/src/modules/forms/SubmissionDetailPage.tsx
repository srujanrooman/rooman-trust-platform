import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ApiError } from '../../services/api'
import { useAuth } from '../../services/auth'
import { AttachmentPanel } from './AttachmentPanel'
import {
  addSubmissionComment,
  assignSubmission,
  downloadSubmissionPdf,
  getForm,
  getSubmission,
  listAttachments,
  listSubmissionComments,
  reviewSubmission,
} from './api'
import type { ReviewDecision } from './types'

const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

export function SubmissionDetailPage() {
  const { id } = useParams<{ id: string }>()
  const { state, can } = useAuth()
  const qc = useQueryClient()

  const canReview = can('form.review')
  const canSubmit = can('form.submit')
  const canRetryScan = can('form.submit') || canReview

  const subQuery = useQuery({
    queryKey: ['form-submission', id],
    queryFn: () => getSubmission(id!),
    enabled: Boolean(id),
  })

  const formId = subQuery.data?.form_id
  const formQuery = useQuery({
    queryKey: ['form', formId],
    queryFn: () => getForm(formId!),
    enabled: Boolean(formId),
  })

  const attQuery = useQuery({
    queryKey: ['form-submission-attachments', id],
    queryFn: () => listAttachments(id!),
    enabled: Boolean(id),
  })

  const [reason, setReason] = useState('')
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const [feedback, setFeedback] = useState<string | null>(null)
  const [assigneeInput, setAssigneeInput] = useState('')
  const [commentBody, setCommentBody] = useState('')

  const commentsQuery = useQuery({
    queryKey: ['form-submission-comments', id],
    queryFn: () => listSubmissionComments(id!),
    enabled: Boolean(id),
  })

  const reviewMut = useMutation({
    mutationFn: (decision: ReviewDecision) => reviewSubmission(id!, decision, reason),
    onSuccess: (updated) => {
      setErrorMsg(null)
      setReason('')
      setFeedback(`Submission marked as "${updated.status}".`)
      void qc.invalidateQueries({ queryKey: ['form-submission', id] })
      void qc.invalidateQueries({ queryKey: ['form-submissions'] })
    },
    onError: (e) => setErrorMsg(errText(e)),
  })

  if (subQuery.isPending) return <p className="text-sm text-slate-600">Loading submission…</p>

  if (subQuery.isError) {
    return (
      <div
        role="alert"
        className="space-y-2 rounded border border-red-200 bg-red-50 p-4 text-sm text-red-800"
      >
        <p>{errText(subQuery.error)}</p>
        <button
          type="button"
          onClick={() => void subQuery.refetch()}
          className="rounded border bg-white px-3 py-1 font-medium"
        >
          Retry
        </button>
      </div>
    )
  }

  const sub = subQuery.data
  if (!sub) return <p className="text-sm text-slate-600">Submission not found.</p>

  const currentUserId = state.status === 'authenticated' ? state.me.user.id : null
  const isExternalVendor =
    state.status === 'authenticated' && state.me.roles.includes('external_vendor')
  const isFourEyesBlocked = currentUserId !== null && sub.submitter_id === currentUserId
  const showReviewPanel = canReview && sub.status === 'submitted' && !isFourEyesBlocked
  const canEditDraft =
    canSubmit &&
    (sub.status === 'draft' || sub.status === 'returned_for_changes') &&
    (currentUserId === sub.submitter_id || (isExternalVendor && sub.vendor_id !== null))

  const pinnedVersion = formQuery.data?.versions.find((v) => v.id === sub.form_version_id)

  const triggerReview = (decision: ReviewDecision) => {
    setFeedback(null)
    if ((decision === 'rejected' || decision === 'returned_for_changes') && !reason.trim()) {
      setErrorMsg('A reason is required when returning or rejecting a submission.')
      return
    }
    setErrorMsg(null)
    reviewMut.mutate(decision)
  }

  return (
    <section className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <Link to="/form-submissions" className="text-xs text-brand underline">
            ← Back to Submissions
          </Link>
          <h1 className="mt-1 text-2xl font-semibold">
            {formQuery.data ? formQuery.data.title : 'Submission Detail'}
          </h1>
          <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-600">
            <span className="rounded bg-slate-100 px-2 py-0.5 font-medium">{sub.status}</span>
            <span>•</span>
            <span>
              Version: {pinnedVersion ? `v${pinnedVersion.version_no}` : sub.form_version_id}
            </span>
            {sub.submitted_at && (
              <>
                <span>•</span>
                <span>Submitted {sub.submitted_at}</span>
              </>
            )}
          </div>
        </div>

        {canEditDraft && (
          <Link
            to={`/forms/${sub.form_id}/submit?submissionId=${sub.id}`}
            className="rounded bg-brand px-4 py-2 text-sm font-medium text-white"
          >
            Edit & Resubmit
          </Link>
        )}
      </div>

      {feedback && (
        <div
          role="status"
          className="rounded border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-900"
        >
          {feedback}
        </div>
      )}

      {errorMsg && (
        <div
          role="alert"
          className="rounded border border-red-200 bg-red-50 p-3 text-sm text-red-800"
        >
          {errorMsg}
        </div>
      )}

      <div className="space-y-3 rounded border bg-white p-4">
        <h2 className="text-lg font-medium">Answers</h2>
        {Object.keys(sub.answers).length === 0 ? (
          <p className="text-sm text-slate-500">No answers recorded.</p>
        ) : (
          <dl className="grid gap-3 sm:grid-cols-2">
            {Object.entries(sub.answers).map(([k, v]) => (
              <div key={k} className="rounded border bg-slate-50 p-3">
                <dt className="font-mono text-xs text-slate-600">{k}</dt>
                <dd className="mt-1 text-sm font-medium">
                  {Array.isArray(v) ? v.join(', ') : String(v)}
                </dd>
              </div>
            ))}
          </dl>
        )}
      </div>

      <div className="space-y-3 rounded border bg-white p-4">
        <h2 className="text-lg font-medium">Attachments</h2>
        <AttachmentPanel
          attachments={attQuery.data?.items ?? []}
          canRetry={canRetryScan}
          onUpdated={() =>
            void qc.invalidateQueries({ queryKey: ['form-submission-attachments', id] })
          }
        />
      </div>

      {canReview && sub.status === 'submitted' && isFourEyesBlocked && (
        <p className="rounded border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
          Four-eyes policy: you cannot review your own submission.
        </p>
      )}

      {showReviewPanel && (
        <div className="space-y-3 rounded border bg-white p-4">
          <h2 className="text-lg font-medium">Review Decision</h2>
          <div>
            <label htmlFor="review-reason" className="block text-sm font-medium">
              Reason (required for Return or Reject)
            </label>
            <textarea
              id="review-reason"
              rows={2}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              className="mt-1 w-full rounded border px-3 py-2 text-sm"
            />
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={reviewMut.isPending}
              onClick={() => triggerReview('accepted')}
              className="rounded bg-emerald-700 px-3 py-2 text-sm font-medium text-white disabled:opacity-50"
            >
              Accept
            </button>
            <button
              type="button"
              disabled={reviewMut.isPending}
              onClick={() => triggerReview('returned_for_changes')}
              className="rounded border border-amber-400 bg-amber-50 px-3 py-2 text-sm font-medium text-amber-900 disabled:opacity-50"
            >
              Return for Changes
            </button>
            <button
              type="button"
              disabled={reviewMut.isPending}
              onClick={() => triggerReview('rejected')}
              className="rounded bg-red-700 px-3 py-2 text-sm font-medium text-white disabled:opacity-50"
            >
              Reject
            </button>
          </div>
        </div>
      )}

      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={() => {
            void downloadSubmissionPdf(sub.id).then((blob) => {
              const url = URL.createObjectURL(blob)
              const a = document.createElement('a')
              a.href = url
              a.download = `submission-${sub.id}.pdf`
              a.click()
              URL.revokeObjectURL(url)
            })
          }}
          className="rounded border bg-white px-3 py-1.5 text-xs font-medium"
        >
          Download PDF
        </button>
        {canReview && (
          <div className="flex items-center gap-2">
            <input
              value={assigneeInput}
              onChange={(e) => setAssigneeInput(e.target.value)}
              placeholder="Assignee User UUID"
              className="rounded border px-2 py-1 text-xs"
            />
            <button
              type="button"
              onClick={() => {
                if (!assigneeInput.trim()) return
                void assignSubmission(sub.id, assigneeInput.trim())
                  .then(() => {
                    setFeedback('Submission assigned.')
                    void qc.invalidateQueries({ queryKey: ['form-submission', id] })
                  })
                  .catch((e) => setErrorMsg(errText(e)))
              }}
              className="rounded border bg-white px-2.5 py-1 text-xs font-medium"
            >
              Assign
            </button>
          </div>
        )}
      </div>

      {sub.approval_stages && sub.approval_stages.length > 0 && (
        <div className="space-y-2 rounded border bg-white p-4">
          <h2 className="text-lg font-medium">Approval Stages</h2>
          <div className="space-y-2">
            {sub.approval_stages.map((st) => (
              <div
                key={st.id}
                className="flex items-center justify-between rounded border px-3 py-2 text-xs"
              >
                <span>
                  <strong>
                    Stage {st.stage_no}: {st.stage_name}
                  </strong>{' '}
                  ({st.required_role})
                </span>
                <span className="rounded bg-slate-100 px-2 py-0.5 font-medium">{st.status}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="space-y-3 rounded border bg-white p-4">
        <h2 className="text-lg font-medium">Comments</h2>
        <div className="space-y-2">
          {(commentsQuery.data?.items ?? []).map((cm) => (
            <div key={cm.id} className="rounded border px-3 py-2 text-xs">
              <p className="text-slate-800">{cm.body}</p>
              <span className="text-slate-500">{cm.created_at}</span>
            </div>
          ))}
        </div>
        <div className="flex gap-2">
          <input
            value={commentBody}
            onChange={(e) => setCommentBody(e.target.value)}
            placeholder="Add a comment..."
            className="flex-1 rounded border px-3 py-1.5 text-sm"
          />
          <button
            type="button"
            onClick={() => {
              if (!commentBody.trim()) return
              void addSubmissionComment(sub.id, commentBody.trim())
                .then(() => {
                  setCommentBody('')
                  void qc.invalidateQueries({ queryKey: ['form-submission-comments', id] })
                })
                .catch((e) => setErrorMsg(errText(e)))
            }}
            className="rounded bg-slate-900 px-3 py-1.5 text-xs font-medium text-white"
          >
            Post Comment
          </button>
        </div>
      </div>

      <div className="space-y-3 rounded border bg-white p-4">
        <h2 className="text-lg font-medium">Lifecycle History</h2>
        <div className="space-y-2">
          {sub.history.map((h) => (
            <div key={h.id} className="rounded border px-3 py-2 text-xs">
              <span className="font-medium">
                {h.from_status ? `${h.from_status} → ${h.to_status}` : h.to_status}
              </span>
              <span className="ml-2 text-slate-500">
                ({h.actor_kind}) • {h.created_at}
              </span>
              {h.reason && <p className="mt-1 text-slate-700">Reason: {h.reason}</p>}
            </div>
          ))}
        </div>
      </div>
    </section>
  )
}
