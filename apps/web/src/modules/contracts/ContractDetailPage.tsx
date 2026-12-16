import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link, useParams } from 'react-router-dom'
import { apiFetch, ApiError, API_BASE_URL, getAccessToken, postJson } from '../../services/api'
import { useAuth } from '../../services/auth'
import { Badge, Button, Input, Select } from '../../shared/theme'
import { ContractDetailEnterpriseSection } from './ContractDetailEnterpriseSection'
import type {
  ContractComment,
  ContractDetail,
  ContractNegotiationRound,
  ContractObligation,
  ContractSuggestion,
  VersionCompare,
} from './types'

const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

async function downloadWithToken(path: string, fallbackName: string) {
  const token = getAccessToken()
  const r = await fetch(`${API_BASE_URL}${path}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    credentials: 'include',
  })
  if (!r.ok) throw new Error('Download failed')
  const blob = await r.blob()
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = fallbackName
  a.click()
  URL.revokeObjectURL(url)
}

export function ContractDetailPage() {
  const { id } = useParams<{ id: string }>()
  const { can, state } = useAuth()
  const qc = useQueryClient()
  const isVendorSide =
    state.status === 'authenticated' && state.me.roles.includes('external_vendor')

  const detail = useQuery({
    queryKey: ['contract', id],
    queryFn: () => apiFetch<ContractDetail>(`/api/v1/contracts/${id}`),
    enabled: Boolean(id) && can('contract.read'),
  })
  const comments = useQuery({
    queryKey: ['contract-comments', id],
    queryFn: () => apiFetch<{ items: ContractComment[] }>(`/api/v1/contracts/${id}/comments`),
    enabled: Boolean(id) && can('contract.read') && !isVendorSide,
  })
  const obligations = useQuery({
    queryKey: ['contract-obligations', id],
    queryFn: () => apiFetch<{ items: ContractObligation[] }>(`/api/v1/contracts/${id}/obligations`),
    enabled: Boolean(id) && can('contract.read') && !isVendorSide,
  })
  const suggestions = useQuery({
    queryKey: ['contract-suggestions', id],
    queryFn: () =>
      apiFetch<{ items: ContractSuggestion[] }>(`/api/v1/contracts/${id}/ai-suggestions`),
    enabled: Boolean(id) && can('ai.job.read') && !isVendorSide,
  })

  const negotiationRounds = useQuery({
    queryKey: ['contract-negotiation-rounds', id],
    queryFn: () =>
      apiFetch<{ items: ContractNegotiationRound[] }>(`/api/v1/contracts/${id}/negotiation-rounds`),
    enabled: Boolean(id) && can('contract.read') && !isVendorSide,
  })

  const collaborators = useQuery({
    queryKey: ['contract-collaborators', id],
    queryFn: () =>
      apiFetch<{ items: { id: string; user_id: string; role: string; created_at: string }[] }>(
        `/api/v1/contracts/${id}/collaborators`,
      ),
    enabled: Boolean(id) && can('contract.read') && !isVendorSide,
  })

  const assignCollaborator = useMutation({
    mutationFn: ({ userId, role }: { userId: string; role: string }) =>
      postJson(`/api/v1/contracts/${id}/collaborators`, { user_id: userId, role }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['contract-collaborators', id] })
      setNewCollabUserId('')
      setNewCollabRole('reviewer')
    },
    onError: (e) => setErr(errText(e)),
  })

  const [newCollabUserId, setNewCollabUserId] = useState('')
  const [newCollabRole, setNewCollabRole] = useState('reviewer')

  const createNegotiationRound = useMutation({
    mutationFn: (title: string) =>
      postJson(`/api/v1/contracts/${id}/negotiation-rounds`, { title }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['contract-negotiation-rounds', id] })
      setNewRoundTitle('')
    },
    onError: (e) => setErr(errText(e)),
  })

  const closeNegotiationRound = useMutation({
    mutationFn: ({ roundNo, summary }: { roundNo: number; summary: string }) =>
      postJson(`/api/v1/contracts/${id}/negotiation-rounds/${roundNo}/close`, { summary }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['contract-negotiation-rounds', id] })
    },
    onError: (e) => setErr(errText(e)),
  })

  const [newRoundTitle, setNewRoundTitle] = useState('')
  const [showNewRoundForm, setShowNewRoundForm] = useState(false)
  const [reason, setReason] = useState('')
  const [newBody, setNewBody] = useState('')
  const [newSummary, setNewSummary] = useState('')
  const [compareRange, setCompareRange] = useState<{ from: number; to: number } | null>(null)
  const [commentText, setCommentText] = useState('')
  const [approvalComment, setApprovalComment] = useState('')
  const [signerName, setSignerName] = useState('')
  const [signerEmail, setSignerEmail] = useState('')
  const [obTitle, setObTitle] = useState('')
  const [obDue, setObDue] = useState('')
  const [obRecurrence, setObRecurrence] = useState('once')
  const [evidenceByOb, setEvidenceByOb] = useState<Record<string, string>>({})
  const [err, setErr] = useState<string | null>(null)
  const [showCollabForm, setShowCollabForm] = useState(false)

  const compare = useQuery({
    queryKey: ['contract-compare', id, compareRange?.from, compareRange?.to],
    queryFn: () =>
      apiFetch<VersionCompare>(
        `/api/v1/contracts/${id}/versions/compare?from_version=${compareRange!.from}&to_version=${compareRange!.to}`,
      ),
    enabled: Boolean(id && compareRange && !isVendorSide),
  })

  const refresh = () => {
    setErr(null)
    void qc.invalidateQueries({ queryKey: ['contract', id] })
    void qc.invalidateQueries({ queryKey: ['contracts'] })
    void qc.invalidateQueries({ queryKey: ['contract-comments', id] })
    void qc.invalidateQueries({ queryKey: ['contract-obligations', id] })
    void qc.invalidateQueries({ queryKey: ['contract-suggestions', id] })
  }

  const action = useMutation({
    mutationFn: (a: string) =>
      postJson(`/api/v1/contracts/${id}/actions/${a}`, { reason: reason || undefined }),
    onSuccess: () => {
      setReason('')
      refresh()
    },
    onError: (e) => setErr(errText(e)),
  })

  const addVersion = useMutation({
    mutationFn: () =>
      postJson(`/api/v1/contracts/${id}/versions`, {
        body_text: newBody,
        summary: newSummary || undefined,
      }),
    onSuccess: () => {
      setNewBody('')
      setNewSummary('')
      refresh()
    },
    onError: (e) => setErr(errText(e)),
  })

  const uploadDoc = useMutation({
    mutationFn: ({ versionNo, file }: { versionNo: number; file: File }) => {
      const fd = new FormData()
      fd.append('file', file)
      return apiFetch(`/api/v1/contracts/${id}/versions/${versionNo}/documents`, {
        method: 'POST',
        body: fd,
      })
    },
    onSuccess: refresh,
    onError: (e) => setErr(errText(e)),
  })

  const addComment = useMutation({
    mutationFn: () => postJson(`/api/v1/contracts/${id}/comments`, { body: commentText }),
    onSuccess: () => {
      setCommentText('')
      refresh()
    },
    onError: (e) => setErr(errText(e)),
  })

  const approveStage = useMutation({
    mutationFn: (decision: 'approve' | 'reject') =>
      postJson(`/api/v1/contracts/${id}/approve`, {
        decision,
        comment: approvalComment || undefined,
      }),
    onSuccess: () => {
      setApprovalComment('')
      refresh()
    },
    onError: (e) => setErr(errText(e)),
  })

  const sendSignature = useMutation({
    mutationFn: () =>
      postJson(`/api/v1/contracts/${id}/send-for-signature`, {
        signers: signerName && signerEmail ? [{ name: signerName, email: signerEmail }] : undefined,
      }),
    onSuccess: refresh,
    onError: (e) => setErr(errText(e)),
  })

  const sandboxSig = useMutation({
    mutationFn: (event_type: string) =>
      postJson(`/api/v1/contracts/${id}/signature-sandbox-event`, { event_type }),
    onSuccess: refresh,
    onError: (e) => setErr(errText(e)),
  })

  const reviewSugg = useMutation({
    mutationFn: ({ sid, decision }: { sid: string; decision: 'accept' | 'reject' }) =>
      postJson(`/api/v1/contracts/ai-suggestions/${sid}/review`, { decision }),
    onSuccess: refresh,
    onError: (e) => setErr(errText(e)),
  })

  const createOb = useMutation({
    mutationFn: () =>
      postJson(`/api/v1/contracts/${id}/obligations`, {
        title: obTitle,
        due_on: obDue,
        recurrence: obRecurrence,
      }),
    onSuccess: () => {
      setObTitle('')
      setObDue('')
      refresh()
    },
    onError: (e) => setErr(errText(e)),
  })

  const completeOb = useMutation({
    mutationFn: ({ oid, note }: { oid: string; note: string }) =>
      apiFetch(`/api/v1/contracts/${id}/obligations/${oid}`, {
        method: 'PUT',
        body: JSON.stringify({ status: 'completed', evidence_note: note }),
      }),
    onSuccess: refresh,
    onError: (e) => setErr(errText(e)),
  })

  const remindOb = useMutation({
    mutationFn: (oid: string) => postJson(`/api/v1/contracts/${id}/obligations/${oid}/remind`, {}),
    onSuccess: refresh,
    onError: (e) => setErr(errText(e)),
  })

  const delegateApproval = useMutation({
    mutationFn: ({
      stageNo,
      toUserId,
      reason,
    }: {
      stageNo: number
      toUserId: string
      reason: string
    }) =>
      postJson(`/api/v1/contracts/${id}/approvals/${stageNo}/delegate`, {
        to_user_id: toUserId,
        reason,
      }),
    onSuccess: refresh,
    onError: (e) => setErr(errText(e)),
  })

  const [delegateStageNo, setDelegateStageNo] = useState(1)
  const [delegateToUserId, setDelegateToUserId] = useState('')
  const [delegateReason, setDelegateReason] = useState('')

  if (detail.isPending) return <p>Loading…</p>
  if (detail.error) return <p role="alert">{errText(detail.error)}</p>
  const c = detail.data
  if (!c) return null

  const versions = c.versions ?? (c.current_version ? [c.current_version] : [])
  const currentVer = versions[0]
  const editable = ['draft', 'in_review', 'changes_requested', 'renewing'].includes(c.status)

  const submitVersion = (e: FormEvent) => {
    e.preventDefault()
    addVersion.mutate()
  }
  const submitComment = (e: FormEvent) => {
    e.preventDefault()
    addComment.mutate()
  }
  const submitOb = (e: FormEvent) => {
    e.preventDefault()
    createOb.mutate()
  }

  return (
    <section className="mx-auto max-w-6xl space-y-6">
      <p className="text-sm">
        <Link className="text-[var(--color-link)] underline" to="/contracts">
          ← All contracts
        </Link>
      </p>
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <h1 className="text-2xl font-semibold">{c.title}</h1>
        <Badge>{c.status}</Badge>
        <Badge>{c.contract_type}</Badge>
        <Badge>v{c.current_version_no}</Badge>
        {c.relationship_kind !== 'original' && <Badge>{c.relationship_kind}</Badge>}
        {c.vendor_status_flag && c.vendor_status_flag !== 'active' && (
          <span role="alert" className="rounded bg-amber-100 px-2 py-0.5 text-xs text-amber-900">
            Vendor status: {c.vendor_status_flag}
          </span>
        )}
      </div>

      {c.status_reason && (
        <p className="mb-4 rounded border border-amber-300 bg-amber-50 p-3 text-sm">
          Note: {c.status_reason}
        </p>
      )}
      {err && (
        <p role="alert" className="mb-3 text-sm text-red-700">
          {err}
        </p>
      )}

      <div className="mb-6 rounded border bg-white p-4 text-sm">
        <p>
          Vendor ID: <span className="font-mono text-xs">{c.vendor_id}</span> · Value:{' '}
          {c.value_amount ? `${c.value_currency ?? ''} ${c.value_amount}` : 'unspecified'} · Term:{' '}
          {c.start_on ?? '—'} → {c.end_on ?? '—'}
        </p>
      </div>

      {!isVendorSide && (
        <div className="mb-6 rounded border bg-white p-4 text-sm">
          <h2 className="mb-2 font-medium">Lifecycle actions</h2>
          <div className="mb-2 flex flex-wrap items-center gap-2">
            <input
              aria-label="Transition reason"
              placeholder="Reason (required for changes/terminate/void)"
              className="rounded border px-2 py-1"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
            {['draft', 'changes_requested'].includes(c.status) && can('contract.submit') && (
              <button
                type="button"
                className="rounded border px-3 py-1"
                onClick={() => action.mutate('submit-review')}
              >
                Submit for review
              </button>
            )}
            {c.status === 'in_review' && can('contract.submit') && (
              <button
                type="button"
                className="rounded bg-brand px-3 py-1 text-white"
                onClick={() => action.mutate('submit-approval')}
              >
                Submit for approval
              </button>
            )}
            {['in_review', 'pending_approval'].includes(c.status) && can('contract.submit') && (
              <button
                type="button"
                className="rounded border px-3 py-1"
                onClick={() => action.mutate('request-changes')}
              >
                Request changes
              </button>
            )}
            {c.status === 'executed' && can('contract.edit') && (
              <button
                type="button"
                className="rounded border px-3 py-1"
                onClick={() => action.mutate('renew')}
              >
                Start renewal
              </button>
            )}
            {c.status === 'renewing' && can('contract.approve') && (
              <button
                type="button"
                className="rounded border px-3 py-1"
                onClick={() => action.mutate('complete-renewal')}
              >
                Complete renewal
              </button>
            )}
            {c.status === 'pending_approval' && !isVendorSide && can('contract.approve') && (
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <input
                  aria-label="Delegate approval stage number"
                  placeholder="Stage number"
                  className="rounded border px-2 py-1"
                  value={delegateStageNo}
                  onChange={(e) => setDelegateStageNo(Number(e.target.value))}
                />
                <input
                  aria-label="Delegate to user ID"
                  placeholder="User ID"
                  className="rounded border px-2 py-1 ml-2"
                  value={delegateToUserId}
                  onChange={(e) => setDelegateToUserId(e.target.value)}
                />
                <input
                  aria-label="Delegate reason"
                  placeholder="Reason"
                  className="rounded border px-2 py-1 ml-2"
                  value={delegateReason}
                  onChange={(e) => setDelegateReason(e.target.value)}
                />
                <button
                  type="button"
                  className="rounded bg-brand px-3 py-1 text-white"
                  onClick={() =>
                    delegateApproval.mutate({
                      stageNo: delegateStageNo,
                      toUserId: delegateToUserId,
                      reason: delegateReason,
                    })
                  }
                >
                  Delegate
                </button>
              </div>
            )}
            {['executed', 'renewing'].includes(c.status) && can('contract.terminate') && (
              <button
                type="button"
                className="rounded border px-3 py-1"
                onClick={() => action.mutate('terminate')}
              >
                Terminate
              </button>
            )}
            {['approved', 'out_for_signature', 'partially_signed'].includes(c.status) &&
              can('contract.send_for_signature') && (
                <button
                  type="button"
                  className="rounded border px-3 py-1"
                  onClick={() => action.mutate('void')}
                >
                  Void
                </button>
              )}
            {['terminated', 'expired', 'voided', 'declined'].includes(c.status) &&
              can('contract.terminate') && (
                <button
                  type="button"
                  className="rounded border px-3 py-1"
                  onClick={() => action.mutate('archive')}
                >
                  Archive
                </button>
              )}
          </div>
        </div>
      )}

      {/* Versions & diff compare */}
      <div className="mb-6 rounded border bg-white p-4 text-sm">
        <h2 className="mb-2 font-medium">Versions</h2>
        {currentVer && (
          <div className="mb-3 rounded bg-slate-50 p-3">
            <div className="mb-1 flex items-center gap-2 font-medium">
              <span>Current v{currentVer.version_no}</span>
              {currentVer.frozen && <Badge>frozen</Badge>}
              <Badge>{currentVer.document_status}</Badge>
            </div>
            <pre className="whitespace-pre-wrap text-xs">{currentVer.body_text}</pre>
            {currentVer.document_status === 'released' && currentVer.document_filename && (
              <button
                type="button"
                className="mt-2 underline"
                onClick={() =>
                  void downloadWithToken(
                    `/api/v1/contracts/${c.id}/versions/${currentVer.version_no}/documents/download`,
                    currentVer.document_filename!,
                  )
                }
              >
                Download attached document ({currentVer.document_filename})
              </button>
            )}
            {!isVendorSide && editable && can('contract.edit') && !currentVer.frozen && (
              <label className="mt-2 block">
                <span className="mr-2 text-xs">Attach PDF/text to v{currentVer.version_no}:</span>
                <input
                  type="file"
                  onChange={(e) => {
                    const file = e.target.files?.[0]
                    if (file) uploadDoc.mutate({ versionNo: currentVer.version_no, file })
                  }}
                />
              </label>
            )}
          </div>
        )}

        {!isVendorSide && versions.length > 1 && (
          <div className="mb-3">
            <button
              type="button"
              className="underline"
              onClick={() =>
                setCompareRange({
                  from: versions[1]!.version_no,
                  to: versions[0]!.version_no,
                })
              }
            >
              Compare v{versions[1]!.version_no} → v{versions[0]!.version_no}
            </button>
            {compare.data && (
              <div className="mt-2 rounded border bg-slate-50 p-2">
                <p className="mb-1 text-xs">
                  +{compare.data.added_lines} / -{compare.data.removed_lines} lines
                </p>
                <pre className="overflow-x-auto text-xs">{compare.data.diff.join('\n')}</pre>
              </div>
            )}
          </div>
        )}

        {!isVendorSide && editable && can('contract.edit') && (
          <form onSubmit={submitVersion} className="space-y-2 border-t pt-3">
            <h3 className="font-medium">Create new immutable version</h3>
            <input
              aria-label="Version summary"
              placeholder="Summary of changes"
              className="w-full rounded border px-2 py-1"
              value={newSummary}
              onChange={(e) => setNewSummary(e.target.value)}
            />
            <textarea
              aria-label="New version text"
              rows={3}
              required
              placeholder="Full agreement text for new version"
              className="w-full rounded border px-2 py-1"
              value={newBody}
              onChange={(e) => setNewBody(e.target.value)}
            />
            <button type="submit" className="rounded border px-3 py-1">
              Save new version
            </button>
          </form>
        )}
      </div>

      {/* Sequential approvals */}
      {!isVendorSide && (c.approvals?.length ?? 0) > 0 && (
        <div className="mb-6 rounded border bg-white p-4 text-sm">
          <h2 className="mb-2 font-medium">Approval chain</h2>
          <ol className="mb-3 space-y-1">
            {c.approvals!.map((a) => (
              <li key={a.id}>
                Stage {a.stage_no}: <strong>{a.stage_name}</strong> ({a.required_role}) —{' '}
                <Badge>{a.status}</Badge> {a.comment && <span>“{a.comment}”</span>}
              </li>
            ))}
          </ol>
          {c.status === 'pending_approval' && can('contract.approve') && (
            <div className="flex flex-wrap items-center gap-2">
              <input
                aria-label="Approval comment"
                placeholder="Approval or rejection comment"
                className="rounded border px-2 py-1"
                value={approvalComment}
                onChange={(e) => setApprovalComment(e.target.value)}
              />
              <button
                type="button"
                className="rounded bg-brand px-3 py-1 text-white"
                onClick={() => approveStage.mutate('approve')}
              >
                Approve stage
              </button>
              <button
                type="button"
                className="rounded border px-3 py-1"
                onClick={() => approveStage.mutate('reject')}
              >
                Reject stage
              </button>
            </div>
          )}
        </div>
      )}

      {/* Signature handoff & evidence */}
      <div className="mb-6 rounded border bg-white p-4 text-sm">
        <h2 className="mb-2 font-medium">Signature &amp; Execution Evidence</h2>
        {!isVendorSide && c.status === 'approved' && can('contract.send_for_signature') && (
          <div className="mb-3 flex flex-wrap items-end gap-2">
            <label>
              <span className="mb-1 block text-xs">Signer name (optional if party set)</span>
              <input
                aria-label="Signer name"
                className="rounded border px-2 py-1"
                value={signerName}
                onChange={(e) => setSignerName(e.target.value)}
              />
            </label>
            <label>
              <span className="mb-1 block text-xs">Signer email</span>
              <input
                aria-label="Signer email"
                type="email"
                className="rounded border px-2 py-1"
                value={signerEmail}
                onChange={(e) => setSignerEmail(e.target.value)}
              />
            </label>
            <button
              type="button"
              className="rounded bg-brand px-3 py-1 text-white"
              onClick={() => sendSignature.mutate()}
            >
              Send for signature
            </button>
          </div>
        )}
        {c.signature_requests.map((sr) => (
          <div key={sr.id} className="mb-2 rounded bg-slate-50 p-2">
            <div>
              Provider: <strong>{sr.provider}</strong> · Envelope: {sr.provider_envelope_id} ·{' '}
              <Badge>{sr.status}</Badge>
            </div>
            <ul className="mt-1 list-disc pl-5 text-xs">
              {sr.signers.map((s) => (
                <li key={s.email}>
                  {s.name} ({s.email}) — {s.status}
                </li>
              ))}
            </ul>
            {sr.has_evidence && (
              <button
                type="button"
                className="mt-2 underline"
                onClick={() =>
                  void downloadWithToken(
                    `/api/v1/contracts/${c.id}/signature-evidence`,
                    `signature-evidence-${c.id}.txt`,
                  )
                }
              >
                Download execution evidence
              </button>
            )}
          </div>
        ))}
        {!isVendorSide &&
          ['out_for_signature', 'partially_signed'].includes(c.status) &&
          can('contract.send_for_signature') && (
            <div className="mt-2 space-x-2">
              <button
                type="button"
                className="rounded border px-3 py-1"
                onClick={() => sandboxSig.mutate('envelope.completed')}
              >
                Complete sandbox signature
              </button>
              <button
                type="button"
                className="rounded border px-3 py-1"
                onClick={() => sandboxSig.mutate('envelope.declined')}
              >
                Simulate decline
              </button>
            </div>
          )}
      </div>

      {/* Advisory analysis */}
      {!isVendorSide && can('ai.job.read') && (suggestions.data?.items.length ?? 0) > 0 && (
        <div className="mb-6 rounded border bg-white p-4 text-sm">
          <h2 className="font-medium">Contract analysis (advisory)</h2>
          <p className="mb-2 text-xs text-slate-600">
            Suggestions come from deterministic rules, not a language model. Nothing is applied
            until you accept it.
          </p>
          <ul className="space-y-2">
            {suggestions.data!.items.map((s) => (
              <li key={s.id} className="rounded border p-2">
                <strong>{s.kind.replace(/_/g, ' ')}</strong>
                {s.value && <>: {s.value}</>} <Badge>{s.severity}</Badge> <Badge>{s.status}</Badge>
                {s.status === 'pending' && can('ai.result.review') && (
                  <span className="ml-2 space-x-2">
                    <button
                      type="button"
                      className="underline"
                      onClick={() => reviewSugg.mutate({ sid: s.id, decision: 'accept' })}
                    >
                      Accept
                    </button>
                    <button
                      type="button"
                      className="underline"
                      onClick={() => reviewSugg.mutate({ sid: s.id, decision: 'reject' })}
                    >
                      Dismiss
                    </button>
                  </span>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Negotiation rounds */}
      {!isVendorSide && can('contract.read') && (
        <div className="mb-6 rounded border bg-white p-4 text-sm">
          <h2 className="mb-2 font-medium flex items-center justify-between gap-2">
            Negotiation Rounds
            {editable && can('contract.edit') && (
              <button
                type="button"
                className="text-xs underline"
                onClick={() => setShowNewRoundForm((prev) => !prev)}
              >
                {showNewRoundForm ? 'Cancel' : 'New Round'}
              </button>
            )}
          </h2>
          {editable && can('contract.edit') && showNewRoundForm && (
            <form
              onSubmit={(e) => {
                e.preventDefault()
                if (!newRoundTitle.trim()) return
                createNegotiationRound.mutate(newRoundTitle)
              }}
              className="mb-4 space-y-2"
            >
              <Input
                label="Round title"
                required
                value={newRoundTitle}
                onChange={(e) => setNewRoundTitle(e.target.value)}
              />
              <Button type="submit" size="sm">
                Create Round
              </Button>
            </form>
          )}
          {(negotiationRounds.data?.items.length ?? 0) === 0 && (
            <p className="text-xs text-[var(--color-ink-muted)]">No negotiation rounds yet.</p>
          )}
          <ul className="space-y-2">
            {(negotiationRounds.data?.items ?? []).map((r) => (
              <li key={r.id} className="rounded border p-2">
                <div className="flex items-center justify-between gap-2">
                  <div>
                    <div className="font-medium">
                      Round {r.round_no}: {r.title}
                      {r.initiated_by_label && (
                        <span className="text-xs text-[var(--color-ink-muted)] ml-2">
                          by {r.initiated_by_label}
                        </span>
                      )}
                    </div>
                    <div className="text-xs text-[var(--color-ink-muted)]">
                      {r.status} · {r.created_at}
                    </div>
                  </div>
                  <div className="flex items-center gap-1">
                    {r.status === 'open' && editable && can('contract.edit') && (
                      <button
                        type="button"
                        className="text-xs underline"
                        onClick={() => {
                          const summary = prompt('Closing summary (optional):')
                          closeNegotiationRound.mutate({
                            roundNo: r.round_no,
                            summary: summary || '',
                          })
                        }}
                      >
                        Close
                      </button>
                    )}
                    {r.summary && (
                      <span className="text-xs text-[var(--color-ink-muted)]">
                        Summary: {r.summary}
                      </span>
                    )}
                  </div>
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Comments */}
      {!isVendorSide && (
        <div className="mb-6 rounded border bg-white p-4 text-sm">
          <h2 className="mb-2 font-medium">Review comments</h2>
          <ul className="mb-3 space-y-1">
            {comments.data?.items.map((cm) => (
              <li key={cm.id}>
                {cm.body} {cm.resolved && <Badge>resolved</Badge>}
              </li>
            ))}
          </ul>
          <form onSubmit={submitComment} className="flex gap-2">
            <input
              aria-label="Review comment"
              required
              className="flex-1 rounded border px-2 py-1"
              value={commentText}
              onChange={(e) => setCommentText(e.target.value)}
            />
            <button type="submit" className="rounded border px-3 py-1">
              Add comment
            </button>
          </form>
        </div>
      )}

      {/* Collaborators */}
      {!isVendorSide && can('contract.edit') && (
        <div className="mb-6 rounded border bg-white p-4 text-sm">
          <h2 className="mb-2 font-medium flex items-center justify-between gap-2">
            Collaborators
            <button
              type="button"
              className="text-xs underline"
              onClick={() => setShowCollabForm((f) => !f)}
            >
              {showCollabForm ? 'Cancel' : 'Add Collaborator'}
            </button>
          </h2>
          {(collaborators.data?.items ?? []).length > 0 && (
            <ul className="mb-3 space-y-1 text-sm">
              {collaborators.data!.items.map((col) => (
                <li key={col.user_id} className="flex items-center justify-between p-1">
                  <span>{col.user_id}</span>
                  <span className="text-xs">{col.role}</span>
                </li>
              ))}
            </ul>
          )}
          {showCollabForm && (
            <form
              onSubmit={(e) => {
                e.preventDefault()
                if (!newCollabUserId.trim()) return
                assignCollaborator.mutate({ userId: newCollabUserId, role: newCollabRole })
              }}
              className="grid gap-2 sm:grid-cols-4"
            >
              <Input
                label="User ID"
                required
                value={newCollabUserId}
                onChange={(e) => setNewCollabUserId(e.target.value)}
              />
              <Select
                label="Role"
                value={newCollabRole}
                onChange={(e) => setNewCollabRole(e.target.value)}
              >
                <option value="owner">owner</option>
                <option value="editor">editor</option>
                <option value="reviewer">reviewer</option>
                <option value="fill_fields">fill_fields</option>
                <option value="viewer">viewer</option>
              </Select>
              <div className="sm:col-span-4">
                <Button type="submit" size="sm">
                  Add
                </Button>
              </div>
            </form>
          )}
        </div>
      )}

      {/* Obligations */}
      {!isVendorSide && (
        <div className="mb-6 rounded border bg-white p-4 text-sm">
          <h2 className="mb-2 font-medium">Obligation register</h2>
          <ul className="mb-3 space-y-2">
            {obligations.data?.items.map((o) => (
              <li key={o.id} className="rounded border p-2">
                <strong>{o.title}</strong> · due {o.due_on} · {o.recurrence} ·{' '}
                <Badge>{o.status}</Badge>
                {o.evidence_note && <div className="text-xs">Evidence: {o.evidence_note}</div>}
                {o.status === 'open' && can('contract.edit') && (
                  <div className="mt-2 flex flex-wrap gap-2">
                    <input
                      aria-label={`Evidence for ${o.title}`}
                      placeholder="Completion evidence note"
                      className="rounded border px-2 py-1 text-xs"
                      value={evidenceByOb[o.id] ?? ''}
                      onChange={(e) => setEvidenceByOb((m) => ({ ...m, [o.id]: e.target.value }))}
                    />
                    <button
                      type="button"
                      className="rounded border px-2 py-1 text-xs"
                      onClick={() =>
                        completeOb.mutate({
                          oid: o.id,
                          note: evidenceByOb[o.id] || 'Completed and verified',
                        })
                      }
                    >
                      Complete
                    </button>
                    <button
                      type="button"
                      className="rounded border px-2 py-1 text-xs"
                      onClick={() => remindOb.mutate(o.id)}
                    >
                      Send reminder
                    </button>
                  </div>
                )}
              </li>
            ))}
          </ul>
          {can('contract.edit') && (
            <form onSubmit={submitOb} className="flex flex-wrap items-end gap-2">
              <label>
                <span className="mb-1 block text-xs">Obligation title</span>
                <input
                  className="rounded border px-2 py-1"
                  required
                  value={obTitle}
                  onChange={(e) => setObTitle(e.target.value)}
                />
              </label>
              <label>
                <span className="mb-1 block text-xs">Due date</span>
                <input
                  type="date"
                  className="rounded border px-2 py-1"
                  required
                  value={obDue}
                  onChange={(e) => setObDue(e.target.value)}
                />
              </label>
              <label>
                <span className="mb-1 block text-xs">Recurrence</span>
                <select
                  className="rounded border px-2 py-1"
                  value={obRecurrence}
                  onChange={(e) => setObRecurrence(e.target.value)}
                >
                  <option value="once">once</option>
                  <option value="monthly">monthly</option>
                  <option value="quarterly">quarterly</option>
                  <option value="annual">annual</option>
                </select>
              </label>
              <button type="submit" className="rounded border px-3 py-1">
                Add obligation
              </button>
            </form>
          )}
        </div>
      )}

      {!isVendorSide && (
        <ContractDetailEnterpriseSection
          contractId={c.id}
          status={c.status}
          versionNo={c.current_version_no}
          currentText={
            c.versions?.find((v) => v.version_no === c.current_version_no)?.body_text ?? ''
          }
        />
      )}
    </section>
  )
}
