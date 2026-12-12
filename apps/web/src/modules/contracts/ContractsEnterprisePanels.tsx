import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { apiFetch, API_BASE_URL, ApiError, getAccessToken, postJson } from '../../services/api'
import { Alert, Badge, Button, Card, DonutChart, Input, Select } from '../../shared/theme'

const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

async function downloadExport(path: string, fallbackName: string) {
  const token = getAccessToken()
  const res = await fetch(`${API_BASE_URL}${path}`, {
    credentials: 'include',
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  })
  if (!res.ok) throw new Error(`Export failed (${res.status})`)
  const blob = await res.blob()
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = fallbackName
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}

export function ContractsAnalyticsPanel() {
  const [err, setErr] = useState<string | null>(null)
  const [purgeResult, setPurgeResult] = useState<string | null>(null)
  const analytics = useQuery({
    queryKey: ['contracts-analytics'],
    queryFn: () =>
      apiFetch<{
        total_contracts: number
        by_status: Record<string, number>
        value_by_currency: Record<string, number>
        renewal_count: number
        gain_loss: { estimated_value_delta: number; actual_value_delta: number }
        obligations: { open: number; overdue: number; completed: number; recurring: number }
        clauses_by_type: Record<string, number>
        counterparties: { vendor_id: string; count: number; total_value: number }[]
      }>('/api/v1/contracts/analytics'),
  })

  if (analytics.isLoading)
    return <p className="text-sm text-[var(--color-ink-muted)]">Loading analytics…</p>
  if (analytics.error) return <Alert tone="danger">{errText(analytics.error)}</Alert>
  const d = analytics.data
  if (!d) return null

  const palette = ['#2D7A3E', '#2563EB', '#D97706', '#DC2626', '#7C3AED', '#0D9488']
  const statusData = Object.entries(d.by_status).map(([label, value], i) => ({
    label,
    value,
    color: palette[i % palette.length] ?? '#2D7A3E',
  }))
  const clauseData = Object.entries(d.clauses_by_type).map(([label, value], i) => ({
    label,
    value,
    color: palette[i % palette.length] ?? '#2D7A3E',
  }))

  return (
    <div className="space-y-4">
      {err && <Alert tone="danger">{err}</Alert>}
      <div className="grid gap-4 md:grid-cols-2">
        <Card title="Contracts by Status">
          <DonutChart
            segments={statusData}
            centerLabel="Contracts"
            centerValue={d.total_contracts}
          />
        </Card>
        <Card title="Clauses by Type">
          <DonutChart
            segments={clauseData}
            centerLabel="Clauses"
            centerValue={clauseData.reduce((s, c) => s + c.value, 0)}
          />
        </Card>
      </div>
      <Card title="Portfolio Value, Gain/Loss & Exportable Reports">
        <div className="mb-3 grid gap-2 text-sm sm:grid-cols-3">
          <div>
            Total contracts: <strong>{d.total_contracts}</strong>
          </div>
          <div>
            Renewals / renewing: <strong>{d.renewal_count}</strong>
          </div>
          <div>
            Obligations (open/overdue/completed):{' '}
            <strong>
              {d.obligations.open}/{d.obligations.overdue}/{d.obligations.completed}
            </strong>
          </div>
          <div>
            Estimated gain/loss: <strong>{d.gain_loss.estimated_value_delta}</strong>
          </div>
          <div>
            Actual gain/loss: <strong>{d.gain_loss.actual_value_delta}</strong>
          </div>
          <div>
            Counterparties: <strong>{d.counterparties.length}</strong>
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          {(['contracts', 'obligations', 'clauses', 'counterparties', 'activity'] as const).map(
            (kind) => (
              <div key={kind} className="flex gap-1">
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() =>
                    void downloadExport(
                      `/api/v1/contracts/reports/${kind}/export?fmt=csv`,
                      `contracts_${kind}.csv`,
                    ).catch((e) => setErr(errText(e)))
                  }
                >
                  {kind} CSV
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() =>
                    void downloadExport(
                      `/api/v1/contracts/reports/${kind}/export?fmt=pdf`,
                      `contracts_${kind}.pdf`,
                    ).catch((e) => setErr(errText(e)))
                  }
                >
                  PDF
                </Button>
              </div>
            ),
          )}
        </div>
      </Card>
      <Card title="Contract Retention Policy Purge">
        <div className="flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            variant="secondary"
            onClick={() =>
              void postJson<{ matched: number; skipped_legal_hold: number; purged: number }>(
                '/api/v1/contracts/retention/purge',
                { older_than_days: 365, dry_run: true },
              )
                .then((r) =>
                  setPurgeResult(
                    `Dry-run: ${r.matched} eligible, ${r.skipped_legal_hold} held by legal hold.`,
                  ),
                )
                .catch((e) => setErr(errText(e)))
            }
          >
            Preview Retention Purge (Dry Run)
          </Button>
          {purgeResult && (
            <span className="text-xs text-[var(--color-ink-muted)]">{purgeResult}</span>
          )}
        </div>
      </Card>
    </div>
  )
}

export function ContractsCalendarPanel() {
  const cal = useQuery({
    queryKey: ['contracts-calendar'],
    queryFn: () =>
      apiFetch<{
        items: { kind: string; date: string; contract_id: string; title: string; status: string }[]
      }>('/api/v1/contracts/calendar'),
  })
  return (
    <Card title="Contract, Renewal & Obligation Calendar">
      {cal.isLoading && <p className="text-sm">Loading calendar…</p>}
      {cal.error && <Alert tone="danger">{errText(cal.error)}</Alert>}
      {cal.data && cal.data.items.length === 0 && (
        <p className="text-sm text-[var(--color-ink-muted)]">No upcoming dates.</p>
      )}
      <ul className="space-y-2 text-sm">
        {(cal.data?.items ?? []).map((ev, i) => (
          <li
            key={`${ev.contract_id}-${ev.date}-${i}`}
            className="flex items-center justify-between rounded border border-[var(--color-border)] px-3 py-2"
          >
            <div>
              <span className="font-mono text-xs text-[var(--color-ink-muted)]">{ev.date}</span>{' '}
              <span className="font-medium">{ev.title}</span>
            </div>
            <Badge
              tone={
                ev.kind === 'expiration' ? 'danger' : ev.kind === 'renewal' ? 'warning' : 'info'
              }
            >
              {ev.kind}
            </Badge>
          </li>
        ))}
      </ul>
    </Card>
  )
}

export function ContractsNotificationsPanel() {
  const qc = useQueryClient()
  const notifs = useQuery({
    queryKey: ['contracts-notifications'],
    queryFn: () =>
      apiFetch<{
        items: {
          id: string
          kind: string
          title: string
          body: string
          read_at: string | null
          created_at: string
        }[]
      }>('/api/v1/contracts/notifications'),
  })
  const prefs = useQuery({
    queryKey: ['contracts-notification-prefs'],
    queryFn: () =>
      apiFetch<{
        email_enabled: boolean
        in_app_enabled: boolean
        renewal_days_before: number
        obligation_days_before: number
      }>('/api/v1/contracts/notification-preferences'),
  })
  const markRead = useMutation({
    mutationFn: (id: string) => postJson(`/api/v1/contracts/notifications/${id}/read`, {}),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['contracts-notifications'] }),
  })
  const toggleEmail = useMutation({
    mutationFn: (email_enabled: boolean) =>
      apiFetch('/api/v1/contracts/notification-preferences', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email_enabled }),
      }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['contracts-notification-prefs'] }),
  })

  return (
    <div className="space-y-4">
      <Card title="Notification Preferences">
        {prefs.data && (
          <div className="flex flex-wrap items-center gap-4 text-sm">
            <span>
              Email alerts: <strong>{prefs.data.email_enabled ? 'Enabled' : 'Disabled'}</strong>
            </span>
            <span>
              In-app alerts: <strong>{prefs.data.in_app_enabled ? 'Enabled' : 'Disabled'}</strong>
            </span>
            <span>
              Renewal notice: <strong>{prefs.data.renewal_days_before}d</strong>
            </span>
            <Button
              size="sm"
              variant="secondary"
              onClick={() => toggleEmail.mutate(!prefs.data.email_enabled)}
            >
              {prefs.data.email_enabled ? 'Disable Email' : 'Enable Email'}
            </Button>
          </div>
        )}
      </Card>
      <Card title="Contract Alerts & Reminders">
        {(notifs.data?.items ?? []).length === 0 ? (
          <p className="text-sm text-[var(--color-ink-muted)]">No notifications yet.</p>
        ) : (
          <ul className="space-y-2 text-sm">
            {(notifs.data?.items ?? []).map((n) => (
              <li
                key={n.id}
                className="flex items-center justify-between rounded border border-[var(--color-border)] p-2"
              >
                <div>
                  <div className="font-medium">{n.title}</div>
                  <div className="text-xs text-[var(--color-ink-muted)]">{n.body}</div>
                </div>
                {!n.read_at && (
                  <Button size="sm" variant="ghost" onClick={() => markRead.mutate(n.id)}>
                    Mark read
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  )
}

export function AiDraftAssistantPanel({ onUseDraft }: { onUseDraft: (text: string) => void }) {
  const [title, setTitle] = useState('')
  const [contractType, setContractType] = useState('msa')
  const [keyTerms, setKeyTerms] = useState('')
  const [draft, setDraft] = useState<{ draft_text: string; disclaimer: string } | null>(null)
  const [err, setErr] = useState<string | null>(null)

  async function generate(e: FormEvent) {
    e.preventDefault()
    setErr(null)
    try {
      const res = await postJson<{ draft_text: string; disclaimer: string }>(
        '/api/v1/contracts/ai/draft',
        {
          title,
          contract_type: contractType,
          key_terms: keyTerms,
        },
      )
      setDraft(res)
    } catch (ex) {
      setErr(errText(ex))
    }
  }

  return (
    <Card title="AI-Assisted Contract Drafting (Advisory)">
      {err && <Alert tone="danger">{err}</Alert>}
      <form onSubmit={(e) => void generate(e)} className="grid gap-3 sm:grid-cols-3">
        <Input label="Draft title" value={title} onChange={(e) => setTitle(e.target.value)} />
        <Select
          label="Draft type"
          value={contractType}
          onChange={(e) => setContractType(e.target.value)}
        >
          <option value="msa">MSA</option>
          <option value="nda">NDA</option>
          <option value="supplier_agreement">Supplier Agreement</option>
          <option value="dpa">DPA</option>
        </Select>
        <Input
          label="Key commercial terms"
          value={keyTerms}
          onChange={(e) => setKeyTerms(e.target.value)}
        />
        <div className="sm:col-span-3">
          <Button type="submit" variant="secondary">
            Generate Advisory Draft
          </Button>
        </div>
      </form>
      {draft && (
        <div className="mt-3 space-y-2 rounded border border-amber-200 bg-amber-50 p-3 text-xs">
          <p className="font-medium text-amber-900">{draft.disclaimer}</p>
          <pre className="max-h-40 overflow-auto whitespace-pre-wrap rounded bg-white p-2">
            {draft.draft_text}
          </pre>
          <Button size="sm" onClick={() => onUseDraft(draft.draft_text)}>
            Use in New Contract Form
          </Button>
        </div>
      )}
    </Card>
  )
}
