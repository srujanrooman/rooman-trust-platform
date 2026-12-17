import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { apiFetch, ApiError, postJson } from '../../services/api'
import { useAuth } from '../../services/auth'
import { ComplianceLayout } from './ComplianceLayout'

const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

interface Framework {
  id: string
  key: string
  name: string
  version: string
  status: string
  requirement_count?: number
  evidence_max_age_days: number
}
interface CoverageRow {
  id: string
  ref: string
  title: string
  state: 'covered' | 'stale' | 'no_evidence' | 'unmapped'
  pending_suggestions: number
  evidence: Record<string, number>
}
interface Coverage {
  framework: Framework
  as_of: string
  summary: {
    covered: number
    stale: number
    no_evidence: number
    unmapped: number
    total: number
    covered_pct: number
  }
  requirements: CoverageRow[]
}
interface Mapping {
  id: string
  control_id: string
  requirement_id: string
  status: string
  origin: string
  method: string
  confidence: number | null
  rationale: string
}

const STATE_LABEL: Record<CoverageRow['state'], string> = {
  covered: 'Covered',
  stale: 'Evidence stale or expired',
  no_evidence: 'Mapped, no verified evidence',
  unmapped: 'Not mapped',
}

function FrameworkDetail({ framework }: { framework: Framework }) {
  const { can } = useAuth()
  const qc = useQueryClient()
  const canManage = can('privacy.evidence.manage')
  const canDecide = can('grc.mapping.decide')
  const [reason, setReason] = useState('')

  const cov = useQuery({
    queryKey: ['grc-coverage', framework.id],
    queryFn: () => apiFetch<Coverage>(`/api/v1/privacy/frameworks/${framework.id}/coverage`),
  })
  const suggested = useQuery({
    queryKey: ['grc-mappings', framework.id],
    queryFn: () =>
      apiFetch<{ items: Mapping[] }>(
        `/api/v1/privacy/mappings?framework_id=${framework.id}&status=suggested`,
      ),
  })
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['grc-coverage', framework.id] })
    void qc.invalidateQueries({ queryKey: ['grc-mappings', framework.id] })
  }
  const suggest = useMutation({
    mutationFn: () => postJson(`/api/v1/privacy/frameworks/${framework.id}/suggest-mappings`),
    onSuccess: refresh,
  })
  const decide = useMutation({
    mutationFn: (v: { id: string; decision: 'approved' | 'rejected' }) =>
      postJson(`/api/v1/privacy/mappings/${v.id}/decide`, {
        decision: v.decision,
        reason: reason.trim() || null,
      }),
    onSuccess: refresh,
  })

  if (cov.isPending) return <p className="text-sm">Loading coverage…</p>
  if (cov.isError) return <p role="alert">{errText(cov.error)}</p>
  const s = cov.data.summary

  return (
    <article className="space-y-4 rounded border bg-white p-4" aria-label="Framework coverage">
      <header>
        <h2 className="text-lg font-semibold">
          {framework.name} <span className="text-sm text-slate-500">v{framework.version}</span>
        </h2>
        <p className="text-sm" aria-live="polite">
          {s.covered} of {s.total} requirements covered ({s.covered_pct}%) as of {cov.data.as_of}.
          Evidence older than {framework.evidence_max_age_days} days counts as stale.
        </p>
        <p className="text-xs text-slate-500">
          Only human-approved mappings with current verified evidence count. Suggestions do not.
        </p>
      </header>

      {canManage && framework.status === 'active' ? (
        <button type="button" disabled={suggest.isPending} onClick={() => suggest.mutate()}>
          Suggest mappings
        </button>
      ) : null}
      {suggest.isError ? <p role="alert">{errText(suggest.error)}</p> : null}

      <table className="w-full text-sm">
        <thead>
          <tr className="text-left">
            <th>Requirement</th>
            <th>State</th>
            <th>Pending suggestions</th>
          </tr>
        </thead>
        <tbody>
          {cov.data.requirements.map((r) => (
            <tr key={r.id}>
              <td>
                {r.ref} — {r.title}
              </td>
              <td>{STATE_LABEL[r.state]}</td>
              <td>{r.pending_suggestions}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <section aria-label="Suggested mappings">
        <h3 className="font-medium">Suggested mappings (unverified)</h3>
        {suggested.data && suggested.data.items.length === 0 ? (
          <p className="text-sm text-slate-600">No suggestions waiting for review.</p>
        ) : null}
        {canDecide && (suggested.data?.items.length ?? 0) > 0 ? (
          <input
            aria-label="Decision reason"
            className="my-2 rounded border px-2 py-1 text-sm"
            placeholder="Reason (required to reject)"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
        ) : null}
        {decide.isError ? <p role="alert">{errText(decide.error)}</p> : null}
        <ul className="space-y-2 text-sm">
          {suggested.data?.items.map((m) => (
            <li key={m.id} className="rounded border p-2">
              <p>
                {m.rationale}{' '}
                <span className="text-xs text-slate-500">
                  ({m.method}, confidence {m.confidence ?? 'n/a'})
                </span>
              </p>
              {canDecide ? (
                <div className="mt-1 flex gap-2">
                  <button
                    type="button"
                    disabled={decide.isPending}
                    onClick={() => decide.mutate({ id: m.id, decision: 'approved' })}
                  >
                    Approve mapping
                  </button>
                  <button
                    type="button"
                    disabled={decide.isPending}
                    onClick={() => decide.mutate({ id: m.id, decision: 'rejected' })}
                  >
                    Reject mapping
                  </button>
                </div>
              ) : (
                <p className="text-xs text-slate-500">Only a compliance officer can decide.</p>
              )}
            </li>
          ))}
        </ul>
      </section>
    </article>
  )
}

export function FrameworksPage() {
  const { can } = useAuth()
  const qc = useQueryClient()
  const [selected, setSelected] = useState<string | null>(null)
  const list = useQuery({
    queryKey: ['grc-frameworks'],
    queryFn: () => apiFetch<{ items: Framework[] }>('/api/v1/privacy/frameworks'),
  })
  const activate = useMutation({
    mutationFn: (pack: string) =>
      postJson('/api/v1/privacy/frameworks/builtin', { pack_key: pack }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['grc-frameworks'] }),
  })
  const chosen = list.data?.items.find((f) => f.id === selected)

  return (
    <ComplianceLayout title="Privacy & Compliance — Frameworks">
      <div className="grid gap-4 lg:grid-cols-[20rem_1fr]">
        <section aria-label="Frameworks" className="space-y-2 rounded border bg-white p-3">
          <h2 className="font-medium">Frameworks</h2>
          {list.isPending ? <p className="text-sm">Loading…</p> : null}
          {list.isError ? <p role="alert">{errText(list.error)}</p> : null}
          {list.data && list.data.items.length === 0 ? (
            <p className="text-sm text-slate-600">No frameworks activated yet.</p>
          ) : null}
          <ul className="space-y-1">
            {list.data?.items.map((f) => (
              <li key={f.id}>
                <button
                  type="button"
                  className="text-left text-sm"
                  onClick={() => setSelected(f.id)}
                >
                  {f.name} v{f.version} ({f.status})
                </button>
              </li>
            ))}
          </ul>
          {can('privacy.evidence.manage') ? (
            <div className="flex gap-2 pt-2">
              <button type="button" onClick={() => activate.mutate('soc2')}>
                Activate SOC 2
              </button>
              <button type="button" onClick={() => activate.mutate('iso27001')}>
                Activate ISO 27001
              </button>
            </div>
          ) : null}
          {activate.isError ? <p role="alert">{errText(activate.error)}</p> : null}
        </section>
        {chosen ? (
          <FrameworkDetail framework={chosen} />
        ) : (
          <p className="text-sm text-slate-600">Select a framework to see its coverage.</p>
        )}
      </div>
    </ComplianceLayout>
  )
}
