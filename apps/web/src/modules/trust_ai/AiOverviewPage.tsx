import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError } from '../../services/api'
import { useAuth } from '../../services/auth'
import { LazyGovernanceScene, RevealSection } from '../../shared/motion'
import { Alert, Badge, Card, IconAi, ProgressGauge, StatCard } from '../../shared/theme'
import { cancelAiJob, getAiUsage, listAiJobs } from './api'
import { TrustAiLayout } from './TrustAiLayout'
import { getTaskLabel, type AiJobStatus } from './types'

const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

const JOB_STATUS_OPTIONS: { value: '' | AiJobStatus; label: string }[] = [
  { value: '', label: 'All statuses' },
  { value: 'queued', label: 'Queued' },
  { value: 'running', label: 'Running' },
  { value: 'needs_review', label: 'Needs review' },
  { value: 'succeeded', label: 'Succeeded' },
  { value: 'rejected_invalid', label: 'Rejected (invalid output)' },
  { value: 'failed', label: 'Failed' },
  { value: 'cancelled', label: 'Cancelled' },
]

export function AiOverviewPage() {
  const { can, state } = useAuth()
  const qc = useQueryClient()
  const isExternal = state.status === 'authenticated' && state.me.roles.includes('external_vendor')
  const canReadJobs = can('ai.job.read')
  const canCreateJobs = can('ai.job.create')
  const canReview = can('ai.result.review') && !isExternal

  const [statusFilter, setStatusFilter] = useState<'' | AiJobStatus>('')
  const [feedback, setFeedback] = useState<string | null>(null)

  const usageQuery = useQuery({
    queryKey: ['ai-usage'],
    queryFn: getAiUsage,
    enabled: canReadJobs,
  })

  const jobsQuery = useQuery({
    queryKey: ['ai-jobs', { statusFilter }],
    queryFn: () =>
      listAiJobs({
        status: statusFilter || undefined,
        limit: 50,
      }),
    enabled: canReadJobs,
  })

  const cancelMut = useMutation({
    mutationFn: (jobId: string) => cancelAiJob(jobId),
    onSuccess: (updated) => {
      setFeedback(`Job ${updated.id} cancelled.`)
      void qc.invalidateQueries({ queryKey: ['ai-jobs'] })
    },
  })

  const refreshAll = () => {
    setFeedback(null)
    void qc.invalidateQueries({ queryKey: ['ai-usage'] })
    void qc.invalidateQueries({ queryKey: ['ai-jobs'] })
  }

  return (
    <TrustAiLayout title="Trust AI">
      <RevealSection>
        <div className="flex flex-wrap items-center justify-between gap-4 rounded-[var(--radius-card)] bg-[#1A1C1E] p-5 text-white shadow-[var(--shadow-card)]">
          <div className="max-w-xl space-y-1">
            <p className="text-xs font-semibold tracking-wide text-[#F9D460]">
              Rooman AI · Private &amp; Human-Reviewed
            </p>
            <h2 className="text-lg font-semibold text-white">Advisory Intelligence Workspace</h2>
            <p className="text-xs text-white/80">
              Grounded analysis powered by local Ollama inference with strict tenant isolation and
              mandatory human review.
            </p>
          </div>
          <LazyGovernanceScene
            variant="ai"
            className="hidden h-28 w-36 shrink-0 rounded-xl border border-white/10 bg-white/5 sm:block"
          />
        </div>
      </RevealSection>

      <div className="rounded border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
        <strong>Advisory-only notice:</strong> AI outputs and confidence scores are advisory signals
        only—not calibrated probabilities or final decisions. Eligible suggestions require human
        review and never bypass owning module permissions or four-eyes controls.
      </div>

      {!canReadJobs ? (
        <div className="rounded border bg-white p-4 text-sm text-slate-700">
          {canReview ? (
            <p>
              You do not have <code>ai.job.read</code> permission for job monitoring.{' '}
              <Link to="/ai-review/queue" className="text-brand underline">
                Open the Review Queue
              </Link>
              .
            </p>
          ) : (
            <p role="alert">You do not have permission to view AI usage or jobs.</p>
          )}
        </div>
      ) : (
        <>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-lg font-medium">Overview &amp; Usage</h2>
            <div className="flex items-center gap-2">
              {canReview && (
                <Link
                  to="/ai-review/queue"
                  className="rounded border bg-white px-3 py-1.5 text-sm hover:bg-slate-100"
                >
                  Open Review Queue
                </Link>
              )}
              <button
                type="button"
                onClick={refreshAll}
                className="rounded border bg-white px-3 py-1.5 text-sm hover:bg-slate-100"
              >
                Refresh
              </button>
            </div>
          </div>

          {feedback && (
            <p
              role="status"
              aria-live="polite"
              className="rounded border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-900"
            >
              {feedback}
            </p>
          )}

          {cancelMut.isError && (
            <p
              role="alert"
              className="rounded border border-red-200 bg-red-50 p-3 text-sm text-red-800"
            >
              {errText(cancelMut.error)}
            </p>
          )}

          <Card className="p-6" aria-live="polite">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-base font-semibold text-[var(--color-ink)]">
                Monthly Quota Usage
              </h3>
              {usageQuery.data ? (
                <Badge tone="info">Period {usageQuery.data.period_key}</Badge>
              ) : null}
            </div>
            {usageQuery.isPending && (
              <p className="text-sm text-[var(--color-ink-muted)]">Loading usage…</p>
            )}
            {usageQuery.isError && <Alert tone="danger">{errText(usageQuery.error)}</Alert>}
            {usageQuery.data && (
              <div className="space-y-5">
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                  <StatCard
                    label="Billing / Quota Period"
                    value={usageQuery.data.period_key}
                    accent="brand"
                    icon={<IconAi className="h-5 w-5" />}
                  />
                  <StatCard
                    label="Jobs Reserved"
                    value={`${usageQuery.data.jobs_reserved} / ${usageQuery.data.jobs_limit}`}
                    accent="blue"
                    progress={
                      usageQuery.data.jobs_limit > 0
                        ? (usageQuery.data.jobs_reserved / usageQuery.data.jobs_limit) * 100
                        : 0
                    }
                  />
                  <StatCard
                    label="Estimated Tokens Reserved"
                    value={`${usageQuery.data.tokens_reserved.toLocaleString()} / ${usageQuery.data.tokens_limit.toLocaleString()}`}
                    accent="gold"
                    progress={
                      usageQuery.data.tokens_limit > 0
                        ? (usageQuery.data.tokens_reserved / usageQuery.data.tokens_limit) * 100
                        : 0
                    }
                  />
                </div>
                <div className="grid gap-4 sm:grid-cols-2">
                  <ProgressGauge
                    label="Job Capacity Utilization"
                    used={usageQuery.data.jobs_reserved}
                    limit={usageQuery.data.jobs_limit}
                    color="#508CCC"
                    showCounts={false}
                  />
                  <ProgressGauge
                    label="Token Budget Utilization"
                    used={usageQuery.data.tokens_reserved}
                    limit={usageQuery.data.tokens_limit}
                    color="#6D73C2"
                    showCounts={false}
                  />
                </div>
              </div>
            )}
          </Card>

          <Card className="p-6">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h3 className="font-medium">Recent AI Jobs</h3>
              <div className="flex items-center gap-2">
                <label htmlFor="ai-job-status-filter" className="text-sm text-slate-700">
                  Status
                </label>
                <select
                  id="ai-job-status-filter"
                  value={statusFilter}
                  onChange={(e) => setStatusFilter(e.target.value as '' | AiJobStatus)}
                  className="rounded border px-2 py-1 text-sm"
                >
                  {JOB_STATUS_OPTIONS.map((opt) => (
                    <option key={opt.value || 'all'} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            {jobsQuery.isPending && <p className="text-sm text-slate-600">Loading AI jobs…</p>}
            {jobsQuery.isError && (
              <p role="alert" className="text-sm text-red-700">
                {errText(jobsQuery.error)}
              </p>
            )}
            {jobsQuery.data && jobsQuery.data.items.length === 0 && (
              <p className="text-sm text-slate-600">No AI jobs match the selected filter.</p>
            )}
            {jobsQuery.data && jobsQuery.data.items.length > 0 && (
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-left text-sm">
                  <thead>
                    <tr className="border-b text-xs text-slate-500">
                      <th className="py-2 pr-3">Task</th>
                      <th className="py-2 pr-3">Module / Subject</th>
                      <th className="py-2 pr-3">Status</th>
                      <th className="py-2 pr-3">Routing Policy</th>
                      <th className="py-2 pr-3">Created</th>
                      <th className="py-2">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {jobsQuery.data.items.map((job) => (
                      <tr key={job.id} className="border-b last:border-b-0">
                        <td className="py-2 pr-3">
                          <div className="font-medium">{getTaskLabel(job.task_key)}</div>
                          <div className="text-xs text-slate-500">{job.task_key}</div>
                        </td>
                        <td className="py-2 pr-3">
                          <div>{job.subject_module}</div>
                          <div className="text-xs text-slate-500">{job.subject_id}</div>
                        </td>
                        <td className="py-2 pr-3">
                          <span className="rounded bg-slate-200 px-2 py-0.5 text-xs">
                            {job.status}
                          </span>
                          {job.error_code && (
                            <div className="mt-1 text-xs text-red-700">{job.error_code}</div>
                          )}
                        </td>
                        <td className="py-2 pr-3 text-xs">{job.routing_policy}</td>
                        <td className="py-2 pr-3 text-xs text-slate-600">
                          {new Date(job.created_at).toLocaleString()}
                        </td>
                        <td className="py-2">
                          {job.status === 'queued' && canCreateJobs && (
                            <button
                              type="button"
                              disabled={cancelMut.isPending}
                              onClick={() => cancelMut.mutate(job.id)}
                              className="rounded border border-red-300 px-2 py-1 text-xs text-red-700 hover:bg-red-50 disabled:opacity-50"
                            >
                              Cancel
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </>
      )}
    </TrustAiLayout>
  )
}
