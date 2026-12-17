import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { apiFetch, ApiError, postJson } from '../../services/api'
import { useAuth } from '../../services/auth'
import { ComplianceLayout } from './ComplianceLayout'

const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

interface Incident {
  id: string
  title: string
  severity: string
  status: string
  notification_deadline: string
  hours_remaining: number | null
  overdue: boolean
  late_notification: boolean
}
interface ScreeningItem {
  record_id: string
  name: string
  likely_required: boolean
  triggers: { trigger: string; detail: string }[]
  open_dpia_id: string | null
  approved_dpia_id: string | null
}
interface Dpia {
  id: string
  title: string
  status: string
  origin: 'human' | 'ai'
  risks: unknown[]
}

function IncidentsSection() {
  const { can } = useAuth()
  const qc = useQueryClient()
  const canManage = can('privacy.incident.manage')
  const canSign = can('privacy.decision.sign')
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [severity, setSeverity] = useState('medium')
  const [reason, setReason] = useState('')

  const list = useQuery({
    queryKey: ['privacy-incidents'],
    queryFn: () => apiFetch<{ items: Incident[] }>('/api/v1/privacy/incidents'),
  })
  const refresh = () => void qc.invalidateQueries({ queryKey: ['privacy-incidents'] })
  const report = useMutation({
    mutationFn: () => postJson('/api/v1/privacy/incidents', { title, description, severity }),
    onSuccess: () => {
      setTitle('')
      setDescription('')
      refresh()
    },
  })
  const step = useMutation({
    mutationFn: (v: { id: string; action: string; body?: unknown }) =>
      postJson(`/api/v1/privacy/incidents/${v.id}/${v.action}`, v.body ?? {}),
    onSuccess: refresh,
  })

  const submit = (e: FormEvent) => {
    e.preventDefault()
    report.mutate()
  }

  return (
    <section aria-label="Privacy incidents" className="space-y-3 rounded border bg-white p-4">
      <h2 className="text-lg font-semibold">Privacy incidents</h2>
      <p className="text-xs text-slate-500">
        The clock starts at detection (72 hours by default). Whether to notify is a human decision.
      </p>
      {canManage ? (
        <form onSubmit={submit} className="flex flex-wrap items-end gap-2 text-sm">
          <input
            aria-label="Incident title"
            className="rounded border px-2 py-1"
            placeholder="Title"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            required
          />
          <input
            aria-label="Incident description"
            className="rounded border px-2 py-1"
            placeholder="What happened"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            required
          />
          <select
            aria-label="Severity"
            className="rounded border px-2 py-1"
            value={severity}
            onChange={(e) => setSeverity(e.target.value)}
          >
            {['low', 'medium', 'high', 'critical'].map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
          <button type="submit" disabled={report.isPending}>
            Report incident
          </button>
        </form>
      ) : null}
      {report.isError ? <p role="alert">{errText(report.error)}</p> : null}
      {step.isError ? <p role="alert">{errText(step.error)}</p> : null}
      {list.data && list.data.items.length === 0 ? (
        <p className="text-sm text-slate-600">No incidents recorded.</p>
      ) : null}
      {canSign ? (
        <input
          aria-label="Decision reason"
          className="rounded border px-2 py-1 text-sm"
          placeholder="Reason for the notification decision"
          value={reason}
          onChange={(e) => setReason(e.target.value)}
        />
      ) : null}
      <ul className="space-y-2 text-sm">
        {list.data?.items.map((i) => (
          <li key={i.id} className="rounded border p-2">
            <p>
              <strong>{i.title}</strong> · {i.severity} · {i.status.replace(/_/g, ' ')}
              {i.overdue ? <span role="status"> · OVERDUE</span> : null}
              {i.late_notification ? ' · notified late' : null}
            </p>
            {i.hours_remaining !== null ? (
              <p className="text-xs text-slate-500">
                {i.hours_remaining >= 0
                  ? `${i.hours_remaining} h left to the deadline`
                  : `${Math.abs(i.hours_remaining)} h past the deadline`}
              </p>
            ) : null}
            <div className="mt-1 flex flex-wrap gap-2">
              {canManage && ['reported', 'assessing'].includes(i.status) ? (
                <button type="button" onClick={() => step.mutate({ id: i.id, action: 'assess' })}>
                  Mark assessing
                </button>
              ) : null}
              {canSign && i.status === 'assessing' ? (
                <>
                  <button
                    type="button"
                    onClick={() =>
                      step.mutate({
                        id: i.id,
                        action: 'decide-notification',
                        body: { notification_required: true, reason },
                      })
                    }
                  >
                    Notification required
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      step.mutate({
                        id: i.id,
                        action: 'decide-notification',
                        body: { notification_required: false, reason },
                      })
                    }
                  >
                    No notification required
                  </button>
                </>
              ) : null}
              {canManage && ['notified', 'no_notification_required'].includes(i.status) ? (
                <button type="button" onClick={() => step.mutate({ id: i.id, action: 'close' })}>
                  Close
                </button>
              ) : null}
            </div>
          </li>
        ))}
      </ul>
    </section>
  )
}

function DpiaSection() {
  const { can } = useAuth()
  const qc = useQueryClient()
  const canManage = can('privacy.dpia.manage')
  const canPlan = can('ai.plan.create')
  const screening = useQuery({
    queryKey: ['dpia-screening'],
    queryFn: () => apiFetch<{ items: ScreeningItem[] }>('/api/v1/privacy/dpias/screening'),
  })
  const dpias = useQuery({
    queryKey: ['dpias'],
    queryFn: () => apiFetch<{ items: Dpia[] }>('/api/v1/privacy/dpias'),
  })
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['dpia-screening'] })
    void qc.invalidateQueries({ queryKey: ['dpias'] })
  }
  const draft = useMutation({
    mutationFn: (recordId: string) =>
      postJson('/api/v1/privacy/dpias', { processing_record_id: recordId }),
    onSuccess: refresh,
  })
  const propose = useMutation({
    mutationFn: () =>
      postJson<{ plan: { id: string } | null; existing_plan_id: string | null; message: string }>(
        '/api/v1/ai/agents/dpia-screening/propose',
      ),
  })

  return (
    <section aria-label="DPIAs" className="space-y-3 rounded border bg-white p-4">
      <h2 className="text-lg font-semibold">Impact assessments (DPIA)</h2>
      <p className="text-xs text-slate-500">
        Screening is rule-based and only suggests where a DPIA may be needed. It is not a legal
        determination.
      </p>
      {canPlan ? (
        <div>
          <button type="button" disabled={propose.isPending} onClick={() => propose.mutate()}>
            Propose DPIA drafts (AI)
          </button>
          {propose.data ? (
            <p role="status" className="text-sm text-slate-600">
              {propose.data.message}{' '}
              {propose.data.plan || propose.data.existing_plan_id ? (
                <Link className="underline" to="/ai-review/plans">
                  Review it in Action Plans
                </Link>
              ) : null}
            </p>
          ) : null}
          {propose.isError ? <p role="alert">{errText(propose.error)}</p> : null}
        </div>
      ) : null}
      {draft.isError ? <p role="alert">{errText(draft.error)}</p> : null}
      <ul className="space-y-1 text-sm">
        {screening.data?.items.map((r) => (
          <li key={r.record_id}>
            {r.name}:{' '}
            {r.likely_required
              ? `likely needs a DPIA (${r.triggers.map((t) => t.trigger.replace(/_/g, ' ')).join(', ')})`
              : 'no DPIA indicators'}
            {r.open_dpia_id ? ' · DPIA in progress' : ''}
            {r.approved_dpia_id ? ' · DPIA approved' : ''}
            {canManage && !r.open_dpia_id && r.likely_required ? (
              <button type="button" className="ml-2" onClick={() => draft.mutate(r.record_id)}>
                Start DPIA
              </button>
            ) : null}
          </li>
        ))}
      </ul>
      <h3 className="font-medium">DPIAs</h3>
      {dpias.data && dpias.data.items.length === 0 ? (
        <p className="text-sm text-slate-600">No DPIAs yet.</p>
      ) : null}
      <ul className="text-sm">
        {dpias.data?.items.map((d) => (
          <li key={d.id}>
            {d.title} · {d.status}
            {d.origin === 'ai' ? ' · drafted by AI, needs human completion' : ''}
          </li>
        ))}
      </ul>
    </section>
  )
}

export function PrivacyDepthPage() {
  return (
    <ComplianceLayout title="Privacy & Compliance — Incidents & DPIAs">
      <div className="grid gap-4 lg:grid-cols-2">
        <IncidentsSection />
        <DpiaSection />
      </div>
    </ComplianceLayout>
  )
}
