import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { ApiError } from '../../services/api'
import { useAuth } from '../../services/auth'
import {
  activateRetentionRule,
  createDeletionAssessment,
  createRetentionRule,
  listDeletionAssessments,
  listRetentionRules,
  retireRetentionRule,
} from './api'
import { ComplianceLayout } from './ComplianceLayout'
import {
  ANCHOR_EVENTS_BY_SCOPE,
  type DeletionAssessmentStatus,
  type PrivacyModuleScope,
  type RetentionAction,
  type RetentionRuleStatus,
} from './types'

const PAGE_LIMIT = 50
const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

export function RetentionPage() {
  const { can } = useAuth()
  const qc = useQueryClient()
  const canRead = can('privacy.read')
  const canManage = can('privacy.retention.manage')

  const [ruleStatusFilter, setRuleStatusFilter] = useState<'' | RetentionRuleStatus>('')
  const [ruleScopeFilter, setRuleScopeFilter] = useState<'' | PrivacyModuleScope>('')
  const [assessStatusFilter, setAssessStatusFilter] = useState<'' | DeletionAssessmentStatus>('')

  const [ruleKey, setRuleKey] = useState('')
  const [moduleScope, setModuleScope] = useState<PrivacyModuleScope>('all')
  const [dataClass, setDataClass] = useState('vendor_pii')
  const [anchorEvent, setAnchorEvent] = useState(
    ANCHOR_EVENTS_BY_SCOPE.all[0] ?? 'owner_adapter_lifecycle',
  )
  const [retentionDays, setRetentionDays] = useState('365')
  const [action, setAction] = useState<RetentionAction>('delete')
  const [priority, setPriority] = useState('100')

  const [assessScope, setAssessScope] = useState<PrivacyModuleScope>('all')
  const [subjectRef, setSubjectRef] = useState('*')
  const [assessDataClass, setAssessDataClass] = useState('vendor_pii')
  const [idempotencyKey, setIdempotencyKey] = useState('')
  const [formError, setFormError] = useState<string | null>(null)
  const [feedback, setFeedback] = useState<string | null>(null)

  const rulesQuery = useQuery({
    queryKey: ['privacy-retention-rules', { ruleStatusFilter, ruleScopeFilter }],
    queryFn: () =>
      listRetentionRules({
        status: ruleStatusFilter || undefined,
        module_scope: ruleScopeFilter || undefined,
        limit: PAGE_LIMIT,
      }),
    enabled: canRead,
  })

  const assessQuery = useQuery({
    queryKey: ['privacy-deletion-assessments', { assessStatusFilter }],
    queryFn: () =>
      listDeletionAssessments({
        status: assessStatusFilter || undefined,
        limit: PAGE_LIMIT,
      }),
    enabled: canRead,
  })

  const createRuleMut = useMutation({
    mutationFn: createRetentionRule,
    onSuccess: (created) => {
      setRuleKey('')
      setFormError(null)
      setFeedback(`Created draft retention rule ${created.rule_key} v${created.version}.`)
      void qc.invalidateQueries({ queryKey: ['privacy-retention-rules'] })
    },
  })

  const activateMut = useMutation({
    mutationFn: activateRetentionRule,
    onSuccess: (updated) => {
      setFeedback(`Activated rule ${updated.rule_key} v${updated.version}.`)
      void qc.invalidateQueries({ queryKey: ['privacy-retention-rules'] })
      void qc.invalidateQueries({ queryKey: ['privacy-deletion-assessments'] })
    },
  })

  const retireMut = useMutation({
    mutationFn: retireRetentionRule,
    onSuccess: (updated) => {
      setFeedback(`Retired rule ${updated.rule_key} v${updated.version}.`)
      void qc.invalidateQueries({ queryKey: ['privacy-retention-rules'] })
      void qc.invalidateQueries({ queryKey: ['privacy-deletion-assessments'] })
    },
  })

  const createAssessMut = useMutation({
    mutationFn: createDeletionAssessment,
    onSuccess: (created) => {
      setIdempotencyKey('')
      setFormError(null)
      setFeedback(`Created dry-run deletion assessment (${created.status}).`)
      void qc.invalidateQueries({ queryKey: ['privacy-deletion-assessments'] })
    },
  })

  const handleScopeChange = (nextScope: PrivacyModuleScope) => {
    setModuleScope(nextScope)
    setAnchorEvent(ANCHOR_EVENTS_BY_SCOPE[nextScope][0] ?? '')
  }

  const handleCreateRule = (e: FormEvent) => {
    e.preventDefault()
    setFormError(null)
    setFeedback(null)
    const days = Number.parseInt(retentionDays, 10)
    const prio = Number.parseInt(priority, 10)
    if (!ruleKey.trim() || !dataClass.trim() || !Number.isFinite(days) || days < 1) {
      setFormError('Rule key, data class, and retention days (>= 1) are required.')
      return
    }
    createRuleMut.mutate({
      rule_key: ruleKey.trim(),
      module_scope: moduleScope,
      data_class: dataClass.trim(),
      anchor_event: anchorEvent,
      retention_days: days,
      action,
      priority: Number.isFinite(prio) && prio >= 0 ? prio : 100,
    })
  }

  const handleCreateAssess = (e: FormEvent) => {
    e.preventDefault()
    setFormError(null)
    setFeedback(null)
    if (!subjectRef.trim()) {
      setFormError('Subject reference is required for deletion assessment.')
      return
    }
    createAssessMut.mutate({
      scope_module: assessScope,
      subject_ref: subjectRef.trim(),
      data_class: assessDataClass.trim() || null,
      idempotency_key: idempotencyKey.trim() || null,
      dry_run: true,
    })
  }

  const rules = rulesQuery.data?.items ?? []
  const assessments = assessQuery.data?.items ?? []

  return (
    <ComplianceLayout title="Retention Rules & Dry-Run Assessments">
      <div className="rounded border border-slate-200 bg-slate-50 px-4 py-2 text-xs text-slate-700">
        Dry-run planning only: destructive deletion execution is unavailable in Step 19 until owner
        modules implement and validate deletion consumers.
      </div>

      {feedback && (
        <p
          role="status"
          className="rounded border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800"
        >
          {feedback}
        </p>
      )}
      {(rulesQuery.isError ||
        assessQuery.isError ||
        createRuleMut.isError ||
        activateMut.isError ||
        retireMut.isError ||
        createAssessMut.isError ||
        formError) && (
        <p
          role="alert"
          className="rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800"
        >
          {formError ??
            errText(
              rulesQuery.error ??
                assessQuery.error ??
                createRuleMut.error ??
                activateMut.error ??
                retireMut.error ??
                createAssessMut.error,
            )}
        </p>
      )}

      {/* Retention Rules */}
      <div className="space-y-4 rounded border bg-white p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-lg font-medium">Retention Rules ({rules.length} loaded)</h2>
          <div className="flex flex-wrap gap-2">
            <select
              aria-label="Filter rules by status"
              value={ruleStatusFilter}
              onChange={(e) => setRuleStatusFilter(e.target.value as '' | RetentionRuleStatus)}
              className="rounded border px-2 py-1 text-sm"
            >
              <option value="">All statuses</option>
              <option value="draft">draft</option>
              <option value="active">active</option>
              <option value="superseded">superseded</option>
              <option value="retired">retired</option>
            </select>
            <select
              aria-label="Filter rules by module scope"
              value={ruleScopeFilter}
              onChange={(e) => setRuleScopeFilter(e.target.value as '' | PrivacyModuleScope)}
              className="rounded border px-2 py-1 text-sm"
            >
              <option value="">All modules</option>
              <option value="all">all</option>
              <option value="vendors">vendors</option>
              <option value="contracts">contracts</option>
              <option value="forms">forms</option>
              <option value="documents">documents</option>
            </select>
          </div>
        </div>

        {!canRead ? (
          <p className="text-sm text-slate-600">You do not have `privacy.read` permission.</p>
        ) : rulesQuery.isPending ? (
          <p aria-live="polite" className="text-sm text-slate-600">
            Loading retention rules…
          </p>
        ) : rules.length === 0 ? (
          <p className="text-sm text-slate-600">No retention rules found.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-sm">
              <thead>
                <tr className="border-b text-slate-600">
                  <th className="py-2 pr-3">Rule Key</th>
                  <th className="py-2 pr-3">Ver</th>
                  <th className="py-2 pr-3">Scope / Anchor</th>
                  <th className="py-2 pr-3">Days / Action / Priority</th>
                  <th className="py-2 pr-3">Status</th>
                  <th className="py-2">Actions</th>
                </tr>
              </thead>
              <tbody>
                {rules.map((r) => (
                  <tr key={r.id} className="border-b last:border-b-0">
                    <td className="py-2 pr-3 font-medium">{r.rule_key}</td>
                    <td className="py-2 pr-3">v{r.version}</td>
                    <td className="py-2 pr-3 text-xs">
                      <div>
                        {r.module_scope} ({r.data_class})
                      </div>
                      <div className="text-slate-500">{r.anchor_event}</div>
                    </td>
                    <td className="py-2 pr-3 text-xs">
                      {r.retention_days}d · {r.action} · p{r.priority}
                    </td>
                    <td className="py-2 pr-3">{r.status}</td>
                    <td className="py-2">
                      {canManage && r.status === 'draft' && (
                        <button
                          type="button"
                          disabled={activateMut.isPending}
                          onClick={() => {
                            if (
                              window.confirm(`Activate ${r.rule_key} v${r.version}? (Human-only)`)
                            ) {
                              setFeedback(null)
                              activateMut.mutate(r.id)
                            }
                          }}
                          className="rounded bg-brand px-2.5 py-1 text-xs font-medium text-white disabled:opacity-50"
                        >
                          Activate
                        </button>
                      )}
                      {canManage && r.status === 'active' && (
                        <button
                          type="button"
                          disabled={retireMut.isPending}
                          onClick={() => {
                            if (
                              window.confirm(`Retire ${r.rule_key} v${r.version}? (Human-only)`)
                            ) {
                              setFeedback(null)
                              retireMut.mutate(r.id)
                            }
                          }}
                          className="rounded border border-slate-700 px-2.5 py-1 text-xs font-medium text-slate-800 disabled:opacity-50"
                        >
                          Retire
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {canManage && (
          <form onSubmit={handleCreateRule} className="space-y-3 border-t pt-4">
            <h3 className="text-sm font-semibold">Create Retention Rule (Draft)</h3>
            <div className="grid gap-3 sm:grid-cols-3">
              <label className="block text-sm">
                <span className="mb-1 block font-medium">Rule Key</span>
                <input
                  type="text"
                  value={ruleKey}
                  onChange={(e) => setRuleKey(e.target.value)}
                  className="w-full rounded border px-3 py-1.5"
                  required
                />
              </label>
              <label className="block text-sm">
                <span className="mb-1 block font-medium">Module Scope</span>
                <select
                  value={moduleScope}
                  onChange={(e) => handleScopeChange(e.target.value as PrivacyModuleScope)}
                  className="w-full rounded border px-3 py-1.5"
                >
                  <option value="all">all</option>
                  <option value="vendors">vendors</option>
                  <option value="contracts">contracts</option>
                  <option value="forms">forms</option>
                  <option value="documents">documents</option>
                </select>
              </label>
              <label className="block text-sm">
                <span className="mb-1 block font-medium">Anchor Event</span>
                <select
                  value={anchorEvent}
                  onChange={(e) => setAnchorEvent(e.target.value)}
                  className="w-full rounded border px-3 py-1.5"
                >
                  {ANCHOR_EVENTS_BY_SCOPE[moduleScope].map((ev) => (
                    <option key={ev} value={ev}>
                      {ev}
                    </option>
                  ))}
                </select>
              </label>
              <label className="block text-sm">
                <span className="mb-1 block font-medium">Data Class</span>
                <input
                  type="text"
                  value={dataClass}
                  onChange={(e) => setDataClass(e.target.value)}
                  className="w-full rounded border px-3 py-1.5"
                  required
                />
              </label>
              <label className="block text-sm">
                <span className="mb-1 block font-medium">Retention Days</span>
                <input
                  type="number"
                  min={1}
                  value={retentionDays}
                  onChange={(e) => setRetentionDays(e.target.value)}
                  className="w-full rounded border px-3 py-1.5"
                  required
                />
              </label>
              <label className="block text-sm">
                <span className="mb-1 block font-medium">Action</span>
                <select
                  value={action}
                  onChange={(e) => setAction(e.target.value as RetentionAction)}
                  className="w-full rounded border px-3 py-1.5"
                >
                  <option value="delete">delete</option>
                  <option value="anonymize">anonymize</option>
                  <option value="archive">archive</option>
                </select>
              </label>
              <label className="block text-sm">
                <span className="mb-1 block font-medium">Priority</span>
                <input
                  type="number"
                  min={0}
                  value={priority}
                  onChange={(e) => setPriority(e.target.value)}
                  className="w-full rounded border px-3 py-1.5"
                />
              </label>
            </div>
            <button
              type="submit"
              disabled={createRuleMut.isPending}
              className="rounded bg-brand px-4 py-1.5 text-sm font-medium text-white disabled:opacity-50"
            >
              {createRuleMut.isPending ? 'Creating…' : 'Create Retention Rule'}
            </button>
          </form>
        )}
      </div>

      {/* Deletion Assessments */}
      <div className="space-y-4 rounded border bg-white p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-lg font-medium">
            Dry-Run Deletion Assessments ({assessments.length} loaded)
          </h2>
          <select
            aria-label="Filter assessments by status"
            value={assessStatusFilter}
            onChange={(e) => setAssessStatusFilter(e.target.value as '' | DeletionAssessmentStatus)}
            className="rounded border px-2 py-1 text-sm"
          >
            <option value="">All statuses</option>
            <option value="awaiting_owner_consumer">awaiting_owner_consumer</option>
            <option value="blocked_by_hold">blocked_by_hold</option>
            <option value="conflict_manual_review">conflict_manual_review</option>
            <option value="stale">stale</option>
            <option value="dry_run_completed">dry_run_completed</option>
          </select>
        </div>

        {!canRead ? null : assessQuery.isPending ? (
          <p aria-live="polite" className="text-sm text-slate-600">
            Loading assessments…
          </p>
        ) : assessments.length === 0 ? (
          <p className="text-sm text-slate-600">No deletion assessments found.</p>
        ) : (
          <div className="space-y-2">
            {assessments.map((a) => (
              <div key={a.id} className="rounded border p-3 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-mono font-medium">
                    {a.scope_module} · {a.subject_ref}
                  </span>
                  <span className="rounded bg-slate-100 px-2 py-0.5 font-medium">{a.status}</span>
                </div>
                <div className="mt-1 text-slate-600">
                  dry_run: {String(a.dry_run)} · Matched rule: {a.retention_rule_id ?? 'None'} ·
                  Blocking holds: {a.blocking_hold_ids.length} · Conflict rules:{' '}
                  {a.conflict_rule_ids.length}
                </div>
                {Object.keys(a.summary_json).length > 0 && (
                  <pre className="mt-2 overflow-x-auto rounded bg-slate-50 p-2 text-[11px] text-slate-700">
                    {JSON.stringify(a.summary_json, null, 2)}
                  </pre>
                )}
              </div>
            ))}
          </div>
        )}

        {canManage && (
          <form onSubmit={handleCreateAssess} className="space-y-3 border-t pt-4">
            <h3 className="text-sm font-semibold">Run Dry-Run Deletion Assessment</h3>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="block text-sm">
                <span className="mb-1 block font-medium">Assessment Scope Module</span>
                <select
                  value={assessScope}
                  onChange={(e) => setAssessScope(e.target.value as PrivacyModuleScope)}
                  className="w-full rounded border px-3 py-1.5"
                >
                  <option value="all">all</option>
                  <option value="vendors">vendors</option>
                  <option value="contracts">contracts</option>
                  <option value="forms">forms</option>
                  <option value="documents">documents</option>
                </select>
              </label>
              <label className="block text-sm">
                <span className="mb-1 block font-medium">Assessment Subject Ref</span>
                <input
                  type="text"
                  value={subjectRef}
                  onChange={(e) => setSubjectRef(e.target.value)}
                  placeholder="* or vendor:<uuid>"
                  className="w-full rounded border px-3 py-1.5"
                  required
                />
              </label>
              <label className="block text-sm">
                <span className="mb-1 block font-medium">Assessment Data Class (optional)</span>
                <input
                  type="text"
                  value={assessDataClass}
                  onChange={(e) => setAssessDataClass(e.target.value)}
                  className="w-full rounded border px-3 py-1.5"
                />
              </label>
              <label className="block text-sm">
                <span className="mb-1 block font-medium">Idempotency Key (optional)</span>
                <input
                  type="text"
                  value={idempotencyKey}
                  onChange={(e) => setIdempotencyKey(e.target.value)}
                  className="w-full rounded border px-3 py-1.5"
                />
              </label>
            </div>
            <button
              type="submit"
              disabled={createAssessMut.isPending}
              className="rounded bg-brand px-4 py-1.5 text-sm font-medium text-white disabled:opacity-50"
            >
              {createAssessMut.isPending ? 'Assessing…' : 'Run Dry-Run Assessment'}
            </button>
          </form>
        )}
      </div>
    </ComplianceLayout>
  )
}
