import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { useAuth } from '../../services/auth'
import { Alert, Button, Card, PageHeader, StatCard } from '../../shared/theme'
import {
  assessAndPurgeForms,
  createFormReport,
  getFormsAnalytics,
  listFormReports,
  runFormReport,
} from './api'

export function FormAnalyticsPage() {
  const { can } = useAuth()
  const qc = useQueryClient()
  const canRead = can('form.read')
  const canBuild = can('form.build')

  const [reportName, setReportName] = useState('')
  const [reportType, setReportType] = useState('list')
  const [recipients, setRecipients] = useState('')
  const [retentionDays, setRetentionDays] = useState(365)
  const [retentionRes, setRetentionRes] = useState<string | null>(null)
  const [reportPreview, setReportPreview] = useState<string | null>(null)

  const analyticsQ = useQuery({
    queryKey: ['forms-analytics'],
    queryFn: () => getFormsAnalytics(),
    enabled: canRead,
  })
  const reportsQ = useQuery({
    queryKey: ['form-reports'],
    queryFn: () => listFormReports(),
    enabled: canRead,
  })

  const createRepMut = useMutation({
    mutationFn: () =>
      createFormReport({
        name: reportName.trim(),
        report_type: reportType,
        recipients: recipients
          .split(',')
          .map((s) => s.trim())
          .filter(Boolean),
      }),
    onSuccess: () => {
      setReportName('')
      setRecipients('')
      void qc.invalidateQueries({ queryKey: ['form-reports'] })
    },
  })

  if (!canRead) {
    return (
      <section className="mx-auto max-w-6xl space-y-4">
        <h1 className="text-2xl font-semibold">Forms Analytics & Reports</h1>
        <Alert tone="danger">You do not have permission to view forms analytics.</Alert>
      </section>
    )
  }

  const a = analyticsQ.data

  function onCreateReport(e: FormEvent) {
    e.preventDefault()
    if (!reportName.trim()) return
    createRepMut.mutate()
  }

  return (
    <section className="mx-auto max-w-7xl space-y-6">
      <PageHeader
        eyebrow="Rooman Forms · Insights & Governance"
        title="Forms Analytics, Reports & Retention"
        actions={
          <Link
            to="/forms"
            className="rounded-[var(--radius-pill)] border border-[var(--color-border-strong)] px-4 py-2 text-sm font-medium"
          >
            ← Back to Forms
          </Link>
        }
      />

      {a && (
        <div className="grid gap-4 sm:grid-cols-4">
          <StatCard label="Total Submissions (30d)" value={a.total_submissions} />
          <StatCard label="Submitted (Non-Draft)" value={a.submitted_count} />
          <StatCard label="Public Views" value={a.total_views} />
          <StatCard label="Conversion Rate" value={`${a.conversion_rate_pct}%`} />
        </div>
      )}

      {a && (
        <Card className="space-y-2">
          <h2 className="text-base font-semibold">Daily Submission Trends</h2>
          {a.daily_trends.length === 0 ? (
            <p className="text-xs text-[var(--color-ink-muted)]">No activity in last 30 days.</p>
          ) : (
            <div className="space-y-1 text-xs">
              {a.daily_trends.map((d) => (
                <div key={d.date} className="flex items-center gap-3">
                  <span className="w-24 font-mono">{d.date}</span>
                  <div
                    className="h-3 rounded bg-indigo-600"
                    style={{ width: `${Math.min(100, d.count * 20)}%` }}
                  />
                  <span>{d.count}</span>
                </div>
              ))}
            </div>
          )}
        </Card>
      )}

      <Card className="space-y-4">
        <h2 className="text-base font-semibold">Custom & Scheduled Reports</h2>
        <form onSubmit={onCreateReport} className="grid gap-3 sm:grid-cols-4">
          <input
            value={reportName}
            onChange={(e) => setReportName(e.target.value)}
            placeholder="Report name"
            className="rounded border px-3 py-1.5 text-sm"
          />
          <select
            value={reportType}
            onChange={(e) => setReportType(e.target.value)}
            className="rounded border px-3 py-1.5 text-sm"
          >
            <option value="list">List</option>
            <option value="kanban">Kanban</option>
            <option value="summary">Summary</option>
          </select>
          <input
            value={recipients}
            onChange={(e) => setRecipients(e.target.value)}
            placeholder="Email recipients (comma-separated)"
            className="rounded border px-3 py-1.5 text-sm"
          />
          <Button type="submit" size="sm" disabled={createRepMut.isPending}>
            Save Report
          </Button>
        </form>

        <div className="space-y-2">
          {(reportsQ.data?.items ?? []).map((rep) => (
            <div
              key={rep.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded border px-3 py-2 text-xs"
            >
              <div>
                <strong>{rep.name}</strong> ({rep.report_type})
              </div>
              <div className="flex gap-2">
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => {
                    void runFormReport(rep.id, false).then((r) => setReportPreview(r.preview))
                  }}
                >
                  Run CSV Preview
                </Button>
              </div>
            </div>
          ))}
        </div>
        {reportPreview && (
          <pre className="overflow-x-auto rounded bg-slate-50 p-3 text-xs">{reportPreview}</pre>
        )}
      </Card>

      {canBuild && (
        <Card className="space-y-3">
          <h2 className="text-base font-semibold">Privacy Retention & Legal-Hold Purge</h2>
          <div className="flex flex-wrap items-center gap-3">
            <input
              type="number"
              min={0}
              value={retentionDays}
              onChange={(e) => setRetentionDays(Number(e.target.value))}
              className="w-28 rounded border px-3 py-1.5 text-sm"
            />
            <Button
              size="sm"
              variant="secondary"
              onClick={() => {
                void assessAndPurgeForms({ retention_days: retentionDays, dry_run: true }).then(
                  (r) =>
                    setRetentionRes(
                      `Dry-run: matched=${r.matched}, skipped_legal_hold=${r.skipped_legal_hold}, eligible=${r.eligible_ids.length}`,
                    ),
                )
              }}
            >
              Dry-Run Assessment
            </Button>
            <Button
              size="sm"
              onClick={() => {
                void assessAndPurgeForms({ retention_days: retentionDays, dry_run: false }).then(
                  (r) =>
                    setRetentionRes(
                      `Purge complete: purged=${r.purged}, skipped_legal_hold=${r.skipped_legal_hold}`,
                    ),
                )
              }}
            >
              Execute Purge
            </Button>
          </div>
          {retentionRes && <p className="text-xs text-slate-700">{retentionRes}</p>}
        </Card>
      )}
    </section>
  )
}
