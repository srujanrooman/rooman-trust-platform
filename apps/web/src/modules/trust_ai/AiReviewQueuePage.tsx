import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError } from '../../services/api'
import { useAuth } from '../../services/auth'
import { getAiReviewQueue } from './api'
import { TrustAiLayout } from './TrustAiLayout'
import {
  AI_TASK_REGISTRY,
  getTaskLabel,
  type AiApplyStatus,
  type AiHumanReviewStatus,
  type AiModule,
} from './types'

const PAGE_SIZE = 25
const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

const INTERNAL_TASKS = Object.values(AI_TASK_REGISTRY).filter(
  (t) => t.subject_module !== 'privacy_compliance' && t.requires_human_review,
)

export function AiReviewQueuePage() {
  const { can, state } = useAuth()
  const isExternal = state.status === 'authenticated' && state.me.roles.includes('external_vendor')
  const canReview = can('ai.result.review') && !isExternal

  const [subjectModule, setSubjectModule] = useState<'' | AiModule>('')
  const [taskKey, setTaskKey] = useState('')
  const [reviewStatus, setReviewStatus] = useState<
    Exclude<AiHumanReviewStatus, 'not_required'> | 'all'
  >('pending')
  const [applyStatus, setApplyStatus] = useState<'' | AiApplyStatus>('')
  const [subjectId, setSubjectId] = useState('')
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  const [offset, setOffset] = useState(0)

  const queueQuery = useQuery({
    queryKey: [
      'ai-review-queue',
      { subjectModule, taskKey, reviewStatus, applyStatus, subjectId, dateFrom, dateTo, offset },
    ],
    queryFn: () =>
      getAiReviewQueue({
        subject_module: subjectModule || undefined,
        task_key: taskKey.trim() || undefined,
        human_review_status: reviewStatus,
        apply_status: applyStatus || undefined,
        subject_id: subjectId.trim() || undefined,
        date_from: dateFrom ? `${dateFrom}T00:00:00Z` : undefined,
        date_to: dateTo ? `${dateTo}T23:59:59Z` : undefined,
        limit: PAGE_SIZE,
        offset,
      }),
    enabled: canReview,
  })

  const resetFilters = () => {
    setSubjectModule('')
    setTaskKey('')
    setReviewStatus('pending')
    setApplyStatus('')
    setSubjectId('')
    setDateFrom('')
    setDateTo('')
    setOffset(0)
  }

  return (
    <TrustAiLayout title="Trust AI — Review Queue">
      {!canReview ? (
        <p role="alert" className="rounded border bg-white p-4 text-sm text-slate-700">
          You do not have permission to access the internal AI Review Queue.
        </p>
      ) : (
        <>
          <div className="rounded border bg-white p-4">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="font-medium">Queue Filters</h2>
              <button
                type="button"
                onClick={resetFilters}
                className="text-xs text-slate-600 underline hover:text-slate-900"
              >
                Reset filters
              </button>
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <div>
                <label
                  htmlFor="rq-module"
                  className="mb-1 block text-xs font-medium text-slate-700"
                >
                  Module
                </label>
                <select
                  id="rq-module"
                  value={subjectModule}
                  onChange={(e) => {
                    setSubjectModule(e.target.value as '' | AiModule)
                    setOffset(0)
                  }}
                  className="w-full rounded border px-2 py-1.5 text-sm"
                >
                  <option value="">All supported modules</option>
                  <option value="vendors">Vendors</option>
                  <option value="contracts">Contracts</option>
                  <option value="forms">Forms</option>
                </select>
              </div>

              <div>
                <label htmlFor="rq-task" className="mb-1 block text-xs font-medium text-slate-700">
                  Task
                </label>
                <select
                  id="rq-task"
                  value={taskKey}
                  onChange={(e) => {
                    setTaskKey(e.target.value)
                    setOffset(0)
                  }}
                  className="w-full rounded border px-2 py-1.5 text-sm"
                >
                  <option value="">All tasks</option>
                  {INTERNAL_TASKS.filter(
                    (t) => !subjectModule || t.subject_module === subjectModule,
                  ).map((t) => (
                    <option key={t.task_key} value={t.task_key}>
                      {t.label}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label
                  htmlFor="rq-status"
                  className="mb-1 block text-xs font-medium text-slate-700"
                >
                  Review Status
                </label>
                <select
                  id="rq-status"
                  value={reviewStatus}
                  onChange={(e) => {
                    setReviewStatus(
                      e.target.value as Exclude<AiHumanReviewStatus, 'not_required'> | 'all',
                    )
                    setOffset(0)
                  }}
                  className="w-full rounded border px-2 py-1.5 text-sm"
                >
                  <option value="pending">Pending</option>
                  <option value="accepted">Accepted</option>
                  <option value="edited">Edited</option>
                  <option value="rejected">Rejected</option>
                  <option value="all">All reviewable</option>
                </select>
              </div>

              <div>
                <label htmlFor="rq-apply" className="mb-1 block text-xs font-medium text-slate-700">
                  Apply Status
                </label>
                <select
                  id="rq-apply"
                  value={applyStatus}
                  onChange={(e) => {
                    setApplyStatus(e.target.value as '' | AiApplyStatus)
                    setOffset(0)
                  }}
                  className="w-full rounded border px-2 py-1.5 text-sm"
                >
                  <option value="">All apply statuses</option>
                  <option value="not_applicable">Not applicable</option>
                  <option value="applied">Applied</option>
                  <option value="apply_failed">Apply failed</option>
                </select>
              </div>

              <div>
                <label
                  htmlFor="rq-subject"
                  className="mb-1 block text-xs font-medium text-slate-700"
                >
                  Subject ID (UUID)
                </label>
                <input
                  id="rq-subject"
                  type="text"
                  value={subjectId}
                  onChange={(e) => {
                    setSubjectId(e.target.value)
                    setOffset(0)
                  }}
                  placeholder="Optional UUID"
                  className="w-full rounded border px-2 py-1.5 text-sm"
                />
              </div>

              <div>
                <label htmlFor="rq-from" className="mb-1 block text-xs font-medium text-slate-700">
                  From Date
                </label>
                <input
                  id="rq-from"
                  type="date"
                  value={dateFrom}
                  onChange={(e) => {
                    setDateFrom(e.target.value)
                    setOffset(0)
                  }}
                  className="w-full rounded border px-2 py-1.5 text-sm"
                />
              </div>

              <div>
                <label htmlFor="rq-to" className="mb-1 block text-xs font-medium text-slate-700">
                  To Date
                </label>
                <input
                  id="rq-to"
                  type="date"
                  value={dateTo}
                  onChange={(e) => {
                    setDateTo(e.target.value)
                    setOffset(0)
                  }}
                  className="w-full rounded border px-2 py-1.5 text-sm"
                />
              </div>
            </div>
          </div>

          {queueQuery.data && (
            <div className="flex flex-wrap items-center gap-3 text-xs text-slate-700">
              <span className="font-medium">Total matching: {queueQuery.data.total}</span>
              {Object.entries(queueQuery.data.summary.by_module).map(([mod, count]) => (
                <span key={mod} className="rounded bg-slate-200 px-2 py-0.5">
                  {mod}: {count}
                </span>
              ))}
            </div>
          )}

          <div className="rounded border bg-white p-4" aria-live="polite">
            {queueQuery.isPending && (
              <p className="text-sm text-slate-600">Loading review queue…</p>
            )}
            {queueQuery.isError && (
              <p role="alert" className="text-sm text-red-700">
                {errText(queueQuery.error)}
              </p>
            )}
            {queueQuery.data && queueQuery.data.items.length === 0 && (
              <p className="text-sm text-slate-600">
                No valid AI results require review for the selected filters.
              </p>
            )}
            {queueQuery.data && queueQuery.data.items.length > 0 && (
              <>
                <div className="overflow-x-auto">
                  <table className="w-full border-collapse text-left text-sm">
                    <thead>
                      <tr className="border-b text-xs text-slate-500">
                        <th className="py-2 pr-3">Task</th>
                        <th className="py-2 pr-3">Module / Subject</th>
                        <th className="py-2 pr-3">Review Status</th>
                        <th className="py-2 pr-3">Apply</th>
                        <th className="py-2 pr-3">Findings / Citations</th>
                        <th className="py-2 pr-3">Advisory Signal</th>
                        <th className="py-2 pr-3">Created</th>
                        <th className="py-2">Action</th>
                      </tr>
                    </thead>
                    <tbody>
                      {queueQuery.data.items.map((item) => (
                        <tr key={item.result_id} className="border-b last:border-b-0">
                          <td className="py-2 pr-3">
                            <div className="font-medium">{getTaskLabel(item.task_key)}</div>
                            <div className="text-xs text-slate-500">{item.task_key}</div>
                          </td>
                          <td className="py-2 pr-3">
                            <div>{item.subject_module}</div>
                            <div className="text-xs text-slate-500">{item.subject_id}</div>
                          </td>
                          <td className="py-2 pr-3">
                            <span className="rounded bg-slate-200 px-2 py-0.5 text-xs">
                              {item.human_review_status}
                            </span>
                          </td>
                          <td className="py-2 pr-3 text-xs">
                            {item.apply_supported ? item.apply_status : 'Advisory only'}
                          </td>
                          <td className="py-2 pr-3 text-xs">
                            {item.finding_count} findings / {item.citation_count} citations
                          </td>
                          <td className="py-2 pr-3 text-xs">
                            {(item.confidence * 100).toFixed(0)}% (advisory)
                          </td>
                          <td className="py-2 pr-3 text-xs text-slate-600">
                            {new Date(item.created_at).toLocaleString()}
                          </td>
                          <td className="py-2">
                            <Link
                              to={`/ai-review/results/${item.result_id}`}
                              className="text-brand text-sm font-medium underline"
                            >
                              Inspect
                            </Link>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                <div className="mt-4 flex items-center justify-between text-sm">
                  <span className="text-slate-600">
                    Showing {offset + 1}–{Math.min(offset + PAGE_SIZE, queueQuery.data.total)} of{' '}
                    {queueQuery.data.total}
                  </span>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      disabled={offset === 0}
                      onClick={() => setOffset((prev) => Math.max(0, prev - PAGE_SIZE))}
                      className="rounded border px-3 py-1 disabled:opacity-50"
                    >
                      Previous
                    </button>
                    <button
                      type="button"
                      disabled={offset + PAGE_SIZE >= queueQuery.data.total}
                      onClick={() => setOffset((prev) => prev + PAGE_SIZE)}
                      className="rounded border px-3 py-1 disabled:opacity-50"
                    >
                      Next
                    </button>
                  </div>
                </div>
              </>
            )}
          </div>
        </>
      )}
    </TrustAiLayout>
  )
}
