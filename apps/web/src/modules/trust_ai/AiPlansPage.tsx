import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { ApiError } from '../../services/api'
import { useAuth } from '../../services/auth'
import { decideAiPlan, getAiLedger, getAiPlan, listAiPlans } from './api'
import { TrustAiLayout } from './TrustAiLayout'
import type { AiPlanView } from './types'

const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

function PlanDetail({ planId }: { planId: string }) {
  const { can, state } = useAuth()
  const qc = useQueryClient()
  const [reason, setReason] = useState('')
  const isHuman = state.status === 'authenticated'
  const canDecide = can('ai.plan.decide') && isHuman
  const canCancel = can('ai.plan.create')

  const q = useQuery({ queryKey: ['ai-plan', planId], queryFn: () => getAiPlan(planId) })
  const act = useMutation({
    mutationFn: (action: 'approve' | 'reject' | 'execute' | 'cancel') =>
      decideAiPlan(planId, action, reason.trim() || undefined),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['ai-plan', planId] })
      void qc.invalidateQueries({ queryKey: ['ai-plans'] })
      void qc.invalidateQueries({ queryKey: ['ai-ledger'] })
    },
  })

  if (q.isPending) return <p className="text-sm">Loading plan…</p>
  if (q.isError) return <p role="alert">{errText(q.error)}</p>
  const plan: AiPlanView = q.data
  const env = plan.envelope

  return (
    <article className="space-y-4 rounded border bg-white p-4" aria-label="Plan detail">
      <header>
        <h2 className="text-lg font-semibold">{plan.title}</h2>
        <p className="text-sm text-slate-600">{plan.goal}</p>
        <p className="mt-1 text-xs text-slate-500">
          Status <strong>{plan.status}</strong> · proposed by {plan.proposed_by_kind}
          {plan.agent_key ? ` (${plan.agent_key})` : ''}
        </p>
      </header>

      <section aria-label="Transparency envelope" className="space-y-2 text-sm">
        <p>
          <strong>What I understood:</strong> {env.understood}
        </p>
        <div>
          <strong>Verified</strong>
          {env.verified.length === 0 ? (
            <span className="text-slate-500"> — nothing verified</span>
          ) : (
            <ul className="list-disc pl-5">
              {env.verified.map((c, i) => (
                <li key={i}>
                  {c.text} <span className="text-xs text-slate-500">[{c.source_ref}]</span>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div>
          <strong>Inferred (not verified)</strong>
          {env.inferred.length === 0 ? (
            <span className="text-slate-500"> — none</span>
          ) : (
            <ul className="list-disc pl-5">
              {env.inferred.map((c, i) => (
                <li key={i}>
                  {c.text} <span className="text-xs text-slate-500">basis: {c.basis}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
        <p>
          <strong>Recommendation:</strong> {env.recommendation}
        </p>
        {env.needs_human.length > 0 ? (
          <div>
            <strong>Needs a human</strong>
            <ul className="list-disc pl-5">
              {env.needs_human.map((n, i) => (
                <li key={i}>{n}</li>
              ))}
            </ul>
          </div>
        ) : null}
      </section>

      <section aria-label="Plan steps">
        <h3 className="font-medium">Steps</h3>
        <ol className="space-y-2 text-sm">
          {plan.steps.map((s) => (
            <li key={s.id} className="rounded border p-2">
              <p>
                <strong>
                  {s.seq}. {s.tool_key}
                </strong>{' '}
                <span className="text-xs text-slate-500">tier {s.tier}</span> — {s.status}
                {s.status === 'succeeded' ? (s.verified ? ' · verified' : ' · NOT verified') : ''}
              </p>
              <p className="text-slate-600">{s.rationale}</p>
              <pre className="overflow-auto text-xs">{JSON.stringify(s.args, null, 2)}</pre>
              {s.error ? <p role="alert">{s.error}</p> : null}
            </li>
          ))}
        </ol>
      </section>

      {act.isError ? <p role="alert">{errText(act.error)}</p> : null}

      <div className="flex flex-wrap items-center gap-2">
        {canDecide && plan.status === 'proposed' ? (
          <>
            <input
              aria-label="Decision reason"
              className="rounded border px-2 py-1 text-sm"
              placeholder="Reason (required to reject)"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
            <button type="button" disabled={act.isPending} onClick={() => act.mutate('approve')}>
              Approve
            </button>
            <button type="button" disabled={act.isPending} onClick={() => act.mutate('reject')}>
              Reject
            </button>
          </>
        ) : null}
        {canDecide && ['approved', 'partial', 'failed'].includes(plan.status) ? (
          <button type="button" disabled={act.isPending} onClick={() => act.mutate('execute')}>
            {plan.status === 'approved' ? 'Execute plan' : 'Retry remaining steps'}
          </button>
        ) : null}
        {canCancel && ['proposed', 'approved'].includes(plan.status) ? (
          <button type="button" disabled={act.isPending} onClick={() => act.mutate('cancel')}>
            Cancel
          </button>
        ) : null}
      </div>

      <section aria-label="Plan ledger">
        <h3 className="font-medium">Ledger</h3>
        <ul className="text-xs text-slate-600">
          {(plan.events ?? []).map((e) => (
            <li key={e.id}>
              {e.created_at?.slice(0, 19).replace('T', ' ')} · {e.event} · {e.actor_kind}
            </li>
          ))}
        </ul>
      </section>
    </article>
  )
}

export function AiPlansPage() {
  const { can } = useAuth()
  const canRead = can('ai.plan.read')
  const [selected, setSelected] = useState<string | null>(null)
  const plans = useQuery({ queryKey: ['ai-plans'], queryFn: () => listAiPlans(), enabled: canRead })
  const ledger = useQuery({ queryKey: ['ai-ledger'], queryFn: getAiLedger, enabled: canRead })

  return (
    <TrustAiLayout title="Trust AI — Action Plans">
      {!canRead ? (
        <p role="alert" className="rounded border bg-white p-4 text-sm text-slate-700">
          You do not have permission to view AI action plans.
        </p>
      ) : (
        <div className="grid gap-4 lg:grid-cols-[22rem_1fr]">
          <div className="space-y-4">
            <section aria-label="Plans" className="rounded border bg-white p-3">
              <h2 className="mb-2 font-medium">Plans</h2>
              {plans.isPending ? <p className="text-sm">Loading…</p> : null}
              {plans.isError ? <p role="alert">{errText(plans.error)}</p> : null}
              {plans.data && plans.data.items.length === 0 ? (
                <p className="text-sm text-slate-600">No AI action plans yet.</p>
              ) : null}
              <ul className="space-y-1">
                {plans.data?.items.map((p) => (
                  <li key={p.id}>
                    <button
                      type="button"
                      className="text-left text-sm"
                      onClick={() => setSelected(p.id)}
                    >
                      {p.title} <span className="text-xs text-slate-500">({p.status})</span>
                    </button>
                  </li>
                ))}
              </ul>
            </section>
            <section aria-label="AI activity ledger" className="rounded border bg-white p-3">
              <h2 className="mb-2 font-medium">AI activity ledger</h2>
              <ul className="space-y-1 text-xs text-slate-600">
                {ledger.data?.items.map((e) => (
                  <li key={e.id}>
                    {e.created_at?.slice(0, 19).replace('T', ' ')} · {e.event} · {e.actor_kind}
                  </li>
                ))}
              </ul>
            </section>
          </div>
          {selected ? (
            <PlanDetail planId={selected} />
          ) : (
            <p className="text-sm text-slate-600">Select a plan to review it.</p>
          )}
        </div>
      )}
    </TrustAiLayout>
  )
}
