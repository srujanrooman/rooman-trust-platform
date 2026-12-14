import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { ApiError } from '../../services/api'
import { useAuth } from '../../services/auth'
import { Button, PageHeader, StatCard } from '../../shared/theme'
import {
  createAuditExport,
  createSiemSubscription,
  deleteSiemSubscription,
  getSecurityDashboard,
  listAlertDeliveries,
  listAlertPreferences,
  listAuditExports,
  listSecurityEvents,
  listSiemDeliveries,
  listSiemSubscriptions,
  retryAlertDeliveries,
  retrySiemDeliveries,
  upsertAlertPreference,
  verifySecurityChain,
} from './securityAuditApi'

const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

export function SecurityDashboardPage() {
  const { can } = useAuth()
  const qc = useQueryClient()

  const canRead = can('audit.read')
  const canExport = can('audit.export')
  const canAdmin = can('tenant.admin')
  const canIntegrations = can('integration.manage')

  // Filters
  const [category, setCategory] = useState('')
  const [severity, setSeverity] = useState('')
  const [outcome, setOutcome] = useState('')
  const [offset, setOffset] = useState(0)

  // Export state
  const [exportFmt, setExportFmt] = useState<'csv' | 'pdf' | 'json' | 'cef'>('csv')

  // Alert pref state
  const [alertType, setAlertType] = useState('directory_sync_failure')
  const [alertSeverity, setAlertSeverity] = useState('medium')
  const [alertRecipients, setAlertRecipients] = useState('')
  const [dedupMins, setDedupMins] = useState(15)

  // SIEM state
  const [siemName, setSiemName] = useState('')
  const [siemUrl, setSiemUrl] = useState('')
  const [siemFmt, setSiemFmt] = useState<'json' | 'cef'>('json')
  const [newSiemSecret, setNewSiemSecret] = useState<string | null>(null)

  const dashQ = useQuery({
    queryKey: ['security-audit', 'dashboard'],
    queryFn: getSecurityDashboard,
    enabled: canRead,
  })
  const eventsQ = useQuery({
    queryKey: ['security-audit', 'events', category, severity, outcome, offset],
    queryFn: () =>
      listSecurityEvents({
        category: category || undefined,
        severity: severity || undefined,
        outcome: outcome || undefined,
        limit: 20,
        offset,
      }),
    enabled: canRead,
  })
  const exportsQ = useQuery({
    queryKey: ['security-audit', 'exports'],
    queryFn: listAuditExports,
    enabled: canExport,
  })
  const prefsQ = useQuery({
    queryKey: ['security-audit', 'alert-prefs'],
    queryFn: listAlertPreferences,
    enabled: canRead,
  })
  const notifDeliveriesQ = useQuery({
    queryKey: ['security-audit', 'alert-deliveries'],
    queryFn: listAlertDeliveries,
    enabled: canRead,
  })
  const siemSubsQ = useQuery({
    queryKey: ['security-audit', 'siem-subs'],
    queryFn: listSiemSubscriptions,
    enabled: canRead,
  })
  const siemDeliveriesQ = useQuery({
    queryKey: ['security-audit', 'siem-deliveries'],
    queryFn: listSiemDeliveries,
    enabled: canRead,
  })

  const verifyChainMut = useMutation({ mutationFn: verifySecurityChain })

  const exportMut = useMutation({
    mutationFn: () =>
      createAuditExport({
        format: exportFmt,
        category: category || null,
        severity: severity || null,
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['security-audit', 'exports'] }),
  })

  const upsertPrefMut = useMutation({
    mutationFn: () =>
      upsertAlertPreference({
        alert_type: alertType,
        enabled: true,
        min_severity: alertSeverity,
        recipients: alertRecipients
          .split(',')
          .map((s) => s.trim())
          .filter(Boolean),
        dedup_window_minutes: dedupMins,
      }),
    onSuccess: () => {
      setAlertRecipients('')
      qc.invalidateQueries({ queryKey: ['security-audit', 'alert-prefs'] })
    },
  })

  const retryNotifsMut = useMutation({
    mutationFn: retryAlertDeliveries,
    onSuccess: () => qc.invalidateQueries({ queryKey: ['security-audit', 'alert-deliveries'] }),
  })

  const createSiemMut = useMutation({
    mutationFn: () =>
      createSiemSubscription({
        name: siemName.trim(),
        url: siemUrl.trim(),
        format: siemFmt,
      }),
    onSuccess: (res) => {
      setSiemName('')
      setSiemUrl('')
      setNewSiemSecret(res.secret_hmac ?? null)
      qc.invalidateQueries({ queryKey: ['security-audit', 'siem-subs'] })
    },
  })

  const deleteSiemMut = useMutation({
    mutationFn: (id: string) => deleteSiemSubscription(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['security-audit', 'siem-subs'] }),
  })

  const retrySiemMut = useMutation({
    mutationFn: retrySiemDeliveries,
    onSuccess: () => qc.invalidateQueries({ queryKey: ['security-audit', 'siem-deliveries'] }),
  })

  if (!canRead) {
    return (
      <PageHeader
        eyebrow="Rooman Trust · Security Operations"
        title="Security Audit & SIEM Dashboard"
        description="You lack audit.read permission to view Security Operations."
      />
    )
  }

  const dash = dashQ.data
  const events = eventsQ.data?.items ?? []
  const totalEvents = eventsQ.data?.total ?? 0
  const maxTrend = Math.max(1, ...(dash?.audit_trends.map((t) => t.total) ?? [1]))

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Rooman Trust · Security Operations"
        title="Security Audit, Alerts & SIEM"
        description="Tamper-evident security timeline, CSV/PDF/CEF audit reports, Rooman Mail alerting, and outbound SIEM streaming."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Link
              to="/vault"
              className="rounded-[var(--radius-pill)] border border-[var(--color-border-strong)] px-4 py-2 text-sm font-medium hover:bg-[var(--color-surface-subtle)]"
            >
              Back to Vault
            </Link>
            <Button
              variant="secondary"
              onClick={() => verifyChainMut.mutate()}
              disabled={verifyChainMut.isPending}
            >
              {verifyChainMut.isPending ? 'Verifying…' : 'Verify Audit Chain'}
            </Button>
          </div>
        }
      />

      {verifyChainMut.data && (
        <div
          role="status"
          className="rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-surface-subtle)] px-4 py-3 text-sm"
        >
          Hash chain integrity: <strong>{verifyChainMut.data.valid ? 'VALID' : 'BROKEN'}</strong> (
          {verifyChainMut.data.checked} event(s) verified)
        </div>
      )}

      {dash && (
        <>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-6">
            <StatCard label="Events (7d)" value={String(dash.summary.total_events_7d)} />
            <StatCard label="Critical / High" value={String(dash.summary.critical_high_count)} />
            <StatCard label="Failed Auth (7d)" value={String(dash.summary.failed_auth_7d)} />
            <StatCard label="Policy Violations" value={String(dash.summary.policy_violations_7d)} />
            <StatCard
              label="Dir Health"
              value={`${dash.directory_health.healthy}/${dash.directory_health.connections}`}
              hint={`${dash.directory_health.failed} failed`}
            />
            <StatCard
              label="SIEM / Mail"
              value={`${dash.siem.delivered} / ${dash.notifications.sent}`}
              hint="Delivered / Sent"
            />
          </div>

          <section className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            <div className="rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-surface)] p-5 shadow-sm">
              <h2 className="text-base font-semibold text-[var(--color-ink)]">
                7-Day Audit Activity &amp; Failed Auth Trends
              </h2>
              {dash.audit_trends.length === 0 ? (
                <p className="mt-3 text-sm text-[var(--color-ink-muted)]">No trend data yet.</p>
              ) : (
                <div className="mt-4 space-y-2">
                  {dash.audit_trends.map((t) => (
                    <div key={t.date} className="flex items-center gap-3 text-xs">
                      <span className="w-24 shrink-0 font-mono text-[var(--color-ink-muted)]">
                        {t.date}
                      </span>
                      <div className="h-3 flex-1 overflow-hidden rounded-full bg-[var(--color-surface-subtle)]">
                        <div
                          className="h-full rounded-full bg-[var(--color-accent)]"
                          style={{ width: `${Math.round((t.total / maxTrend) * 100)}%` }}
                        />
                      </div>
                      <span className="w-20 text-right">
                        {t.total} ({t.failed_auth} err)
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-surface)] p-5 shadow-sm">
              <h2 className="text-base font-semibold text-[var(--color-ink)]">
                Critical &amp; High Severity Alerts
              </h2>
              {dash.critical_high_alerts.length === 0 ? (
                <p className="mt-3 text-sm text-[var(--color-ink-muted)]">
                  No critical or high severity alerts.
                </p>
              ) : (
                <ul className="mt-3 space-y-2 text-xs">
                  {dash.critical_high_alerts.map((a) => (
                    <li
                      key={a.id}
                      className="flex items-center justify-between rounded-[var(--radius-md)] border border-[var(--color-border)] px-3 py-2"
                    >
                      <div>
                        <span className="font-semibold uppercase text-[var(--color-danger)]">
                          [{a.severity}]
                        </span>{' '}
                        <span className="font-medium">{a.action}</span>
                      </div>
                      <span className="text-[var(--color-ink-muted)]">{a.occurred_at}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </section>
        </>
      )}

      {/* Centralized Security Audit Timeline & Reports */}
      <section className="rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-surface)] p-5 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-base font-semibold text-[var(--color-ink)]">
            Security Audit Timeline ({totalEvents})
          </h2>
          {canExport && (
            <div className="flex items-center gap-2">
              <select
                value={exportFmt}
                onChange={(e) => setExportFmt(e.target.value as 'csv' | 'pdf' | 'json' | 'cef')}
                className="rounded-[var(--radius-md)] border border-[var(--color-border)] px-2.5 py-1.5 text-sm"
              >
                <option value="csv">CSV</option>
                <option value="pdf">PDF</option>
                <option value="json">JSON</option>
                <option value="cef">CEF</option>
              </select>
              <Button onClick={() => exportMut.mutate()} disabled={exportMut.isPending}>
                {exportMut.isPending ? 'Generating…' : 'Generate Export'}
              </Button>
            </div>
          )}
        </div>

        <div className="mt-3 flex flex-wrap gap-3 text-sm">
          <input
            value={category}
            onChange={(e) => {
              setCategory(e.target.value)
              setOffset(0)
            }}
            placeholder="Filter category (scim, directory, vault…)"
            className="rounded-[var(--radius-md)] border border-[var(--color-border)] px-3 py-1.5"
          />
          <select
            value={severity}
            onChange={(e) => {
              setSeverity(e.target.value)
              setOffset(0)
            }}
            className="rounded-[var(--radius-md)] border border-[var(--color-border)] px-3 py-1.5"
          >
            <option value="">All severities</option>
            <option value="info">info</option>
            <option value="low">low</option>
            <option value="medium">medium</option>
            <option value="high">high</option>
            <option value="critical">critical</option>
          </select>
          <select
            value={outcome}
            onChange={(e) => {
              setOutcome(e.target.value)
              setOffset(0)
            }}
            className="rounded-[var(--radius-md)] border border-[var(--color-border)] px-3 py-1.5"
          >
            <option value="">All outcomes</option>
            <option value="ok">ok</option>
            <option value="failed">failed</option>
            <option value="denied">denied</option>
          </select>
        </div>

        <div className="mt-4 overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b text-[var(--color-ink-muted)]">
              <tr>
                <th className="py-2 pr-3">Time</th>
                <th className="py-2 pr-3">Severity</th>
                <th className="py-2 pr-3">Category</th>
                <th className="py-2 pr-3">Action</th>
                <th className="py-2 pr-3">Outcome</th>
                <th className="py-2 pr-3">Correlation</th>
              </tr>
            </thead>
            <tbody className="divide-y">
              {events.map((ev) => (
                <tr key={ev.id}>
                  <td className="py-2 pr-3 font-mono">{ev.occurred_at}</td>
                  <td className="py-2 pr-3 uppercase font-medium">{ev.severity}</td>
                  <td className="py-2 pr-3">{ev.category}</td>
                  <td className="py-2 pr-3 font-medium">{ev.action}</td>
                  <td className="py-2 pr-3">{ev.outcome}</td>
                  <td className="py-2 pr-3 font-mono">{ev.correlation_id}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="mt-3 flex items-center justify-between text-xs">
          <Button
            variant="secondary"
            disabled={offset === 0}
            onClick={() => setOffset((p) => Math.max(0, p - 20))}
          >
            Previous
          </Button>
          <Button
            variant="secondary"
            disabled={offset + 20 >= totalEvents}
            onClick={() => setOffset((p) => p + 20)}
          >
            Next
          </Button>
        </div>

        {(exportsQ.data?.items.length ?? 0) > 0 && (
          <div className="mt-5 border-t pt-4">
            <h3 className="text-xs font-semibold uppercase text-[var(--color-ink-muted)]">
              Generated Audit Exports
            </h3>
            <ul className="mt-2 space-y-1.5 text-xs">
              {(exportsQ.data?.items ?? []).map((ex) => (
                <li key={ex.id} className="flex items-center justify-between">
                  <span>
                    {ex.format.toUpperCase()} · {ex.row_count} row(s) · {ex.created_at}
                  </span>
                  <a
                    href={`/api/v1/security-audit/exports/${ex.id}/download`}
                    className="font-medium text-[var(--color-accent)] hover:underline"
                  >
                    Download
                  </a>
                </li>
              ))}
            </ul>
          </div>
        )}
      </section>

      {/* Rooman Mail Security Alerts & SIEM Streaming */}
      <section className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <div className="rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-surface)] p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-semibold text-[var(--color-ink)]">
              Rooman Mail Security Alerts
            </h2>
            {canAdmin && (
              <Button
                variant="secondary"
                onClick={() => retryNotifsMut.mutate()}
                disabled={retryNotifsMut.isPending}
              >
                Retry Failed
              </Button>
            )}
          </div>
          {canAdmin && (
            <form
              onSubmit={(e: FormEvent) => {
                e.preventDefault()
                upsertPrefMut.mutate()
              }}
              className="mt-3 grid grid-cols-2 gap-2.5 text-xs"
            >
              <select
                value={alertType}
                onChange={(e) => setAlertType(e.target.value)}
                className="rounded border px-2 py-1.5"
              >
                <option value="directory_sync_failure">directory_sync_failure</option>
                <option value="scim_token_lifecycle">scim_token_lifecycle</option>
                <option value="emergency_break_glass">emergency_break_glass</option>
                <option value="suspicious_reveal">suspicious_reveal</option>
                <option value="failed_auth_mfa">failed_auth_mfa</option>
                <option value="policy_violation">policy_violation</option>
                <option value="rotation_failure">rotation_failure</option>
              </select>
              <select
                value={alertSeverity}
                onChange={(e) => setAlertSeverity(e.target.value)}
                className="rounded border px-2 py-1.5"
              >
                <option value="info">info</option>
                <option value="low">low</option>
                <option value="medium">medium</option>
                <option value="high">high</option>
                <option value="critical">critical</option>
              </select>
              <input
                required
                value={alertRecipients}
                onChange={(e) => setAlertRecipients(e.target.value)}
                placeholder="secops@rooman.test"
                className="col-span-2 rounded border px-2 py-1.5"
              />
              <input
                type="number"
                min={1}
                max={1440}
                value={dedupMins}
                onChange={(e) => setDedupMins(Number(e.target.value))}
                className="rounded border px-2 py-1.5"
              />
              <Button type="submit" disabled={upsertPrefMut.isPending}>
                Save Alert Rule
              </Button>
            </form>
          )}
          <ul className="mt-4 space-y-1.5 text-xs">
            {(prefsQ.data?.items ?? []).map((pr) => (
              <li key={pr.id} className="rounded border px-2.5 py-1.5">
                <strong>{pr.alert_type}</strong> ({pr.min_severity}+) → {pr.recipients.join(', ')}
              </li>
            ))}
          </ul>
          {(notifDeliveriesQ.data?.items.length ?? 0) > 0 && (
            <div className="mt-4 text-xs text-[var(--color-ink-muted)]">
              Recent deliveries:{' '}
              {(notifDeliveriesQ.data?.items ?? [])
                .slice(0, 5)
                .map((d) => `${d.alert_type}:${d.status}`)
                .join(' · ')}
            </div>
          )}
        </div>

        <div className="rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-surface)] p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-semibold text-[var(--color-ink)]">
              SIEM Webhook Streaming
            </h2>
            {canIntegrations && (
              <Button
                variant="secondary"
                onClick={() => retrySiemMut.mutate()}
                disabled={retrySiemMut.isPending}
              >
                Retry SIEM
              </Button>
            )}
          </div>
          {newSiemSecret && (
            <div className="mt-3 rounded border border-[var(--color-warning)]/40 bg-[var(--color-warning)]/10 p-2.5 text-xs">
              HMAC Secret (copy now): <code className="font-mono">{newSiemSecret}</code>
            </div>
          )}
          {canIntegrations && (
            <form
              onSubmit={(e: FormEvent) => {
                e.preventDefault()
                createSiemMut.mutate()
              }}
              className="mt-3 grid grid-cols-2 gap-2.5 text-xs"
            >
              <input
                required
                value={siemName}
                onChange={(e) => setSiemName(e.target.value)}
                placeholder="Rooman SOC SIEM"
                className="rounded border px-2 py-1.5"
              />
              <select
                value={siemFmt}
                onChange={(e) => setSiemFmt(e.target.value as 'json' | 'cef')}
                className="rounded border px-2 py-1.5"
              >
                <option value="json">JSON</option>
                <option value="cef">CEF</option>
              </select>
              <input
                required
                value={siemUrl}
                onChange={(e) => setSiemUrl(e.target.value)}
                placeholder="https://siem.rooman.internal/ingest"
                className="col-span-2 rounded border px-2 py-1.5"
              />
              {createSiemMut.isError && (
                <p className="col-span-2 text-[var(--color-danger)]">
                  {errText(createSiemMut.error)}
                </p>
              )}
              <Button type="submit" disabled={createSiemMut.isPending} className="col-span-2">
                Add SIEM Subscription
              </Button>
            </form>
          )}
          <ul className="mt-4 space-y-1.5 text-xs">
            {(siemSubsQ.data?.items ?? []).map((sub) => (
              <li
                key={sub.id}
                className="flex items-center justify-between rounded border px-2.5 py-1.5"
              >
                <span>
                  <strong>{sub.name}</strong> ({sub.format.toUpperCase()}) · {sub.url}
                </span>
                {canIntegrations && (
                  <Button variant="secondary" onClick={() => deleteSiemMut.mutate(sub.id)}>
                    Delete
                  </Button>
                )}
              </li>
            ))}
          </ul>
          {(siemDeliveriesQ.data?.items.length ?? 0) > 0 && (
            <div className="mt-4 text-xs text-[var(--color-ink-muted)]">
              Recent SIEM deliveries:{' '}
              {(siemDeliveriesQ.data?.items ?? [])
                .slice(0, 5)
                .map((d) => `${d.status}(${d.attempts})`)
                .join(' · ')}
            </div>
          )}
        </div>
      </section>
    </div>
  )
}
