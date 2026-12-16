import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { apiFetch, API_BASE_URL, ApiError, getAccessToken, postJson } from '../../services/api'
import { useAuth } from '../../services/auth'
import { Alert, Badge, Button, Card, Input, Select } from '../../shared/theme'
import { RichContractEditor } from './RichContractEditor'

const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

async function downloadFile(path: string, filename: string, init?: RequestInit) {
  const token = getAccessToken()
  const res = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    credentials: 'include',
    headers: {
      ...(init?.headers ?? {}),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
  })
  if (!res.ok) throw new Error(`Download failed (${res.status})`)
  const blob = await res.blob()
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}

export function ContractDetailEnterpriseSection({
  contractId,
  status,
  versionNo,
  currentText = '',
}: {
  contractId: string
  status: string
  versionNo: number
  currentText?: string
}) {
  const { can } = useAuth()
  // Mirrors the server's MUTABLE_STATUSES: redlines, custom fields and the draft are frozen otherwise.
  const mutable = ['draft', 'in_review', 'changes_requested', 'renewing'].includes(status)
  const qc = useQueryClient()
  const [err, setErr] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [redlineForm, setRedlineForm] = useState({
    section_label: 'Body',
    original_text: '',
    proposed_text: '',
    rationale: '',
  })
  const [shareForm, setShareForm] = useState({
    recipient_email: '',
    recipient_name: '',
    permission: 'comment',
    expires_in_days: '7',
    password: '',
  })
  const [createdToken, setCreatedToken] = useState<string | null>(null)
  const [aiNote, setAiNote] = useState<string | null>(null)
  const [witnessForm, setWitnessForm] = useState({
    witness_name: '',
    witness_email: '',
    statement: '',
  })
  const [metaForm, setMetaForm] = useState({
    value_amount: '',
    start_on: '',
    end_on: '',
    custom_key: '',
    custom_val: '',
  })

  const redlines = useQuery({
    queryKey: ['contract-redlines', contractId],
    queryFn: () =>
      apiFetch<{
        items: {
          id: string
          section_label: string
          original_text: string
          proposed_text: string
          status: string
          external_author_label?: string | null
        }[]
      }>(`/api/v1/contracts/${contractId}/redlines`),
  })

  const shareLinks = useQuery({
    queryKey: ['contract-share-links', contractId],
    queryFn: () =>
      apiFetch<{
        items: {
          id: string
          recipient_email: string
          recipient_name: string
          permission: string
          password_protected: boolean
          expires_at: string
          revoked_at: string | null
          access_count: number
        }[]
      }>(`/api/v1/contracts/${contractId}/share-links`),
  })

  const activity = useQuery({
    queryKey: ['contract-activity', contractId],
    queryFn: () =>
      apiFetch<{ items: { id: string; action: string; outcome: string; occurred_at: string }[] }>(
        `/api/v1/contracts/${contractId}/activity`,
      ),
  })

  const refreshAll = () => {
    void qc.invalidateQueries({ queryKey: ['contract', contractId] })
    void qc.invalidateQueries({ queryKey: ['contract-redlines', contractId] })
    void qc.invalidateQueries({ queryKey: ['contract-share-links', contractId] })
    void qc.invalidateQueries({ queryKey: ['contract-activity', contractId] })
  }

  const createRedline = useMutation({
    mutationFn: () => postJson(`/api/v1/contracts/${contractId}/redlines`, redlineForm),
    onSuccess: () => {
      setRedlineForm({ section_label: 'Body', original_text: '', proposed_text: '', rationale: '' })
      setNotice('Redline proposed.')
      refreshAll()
    },
    onError: (e) => setErr(errText(e)),
  })

  const decideRedline = useMutation({
    mutationFn: (v: { id: string; decision: 'accept' | 'reject' }) =>
      postJson(`/api/v1/contracts/${contractId}/redlines/${v.id}/decide`, { decision: v.decision }),
    onSuccess: refreshAll,
    onError: (e) => setErr(errText(e)),
  })

  const createShare = useMutation({
    mutationFn: () =>
      postJson<{ share_token: string }>(`/api/v1/contracts/${contractId}/share-links`, {
        ...shareForm,
        expires_in_days: Number(shareForm.expires_in_days) || 7,
        password: shareForm.password || null,
      }),
    onSuccess: (res) => {
      setCreatedToken(res.share_token)
      setShareForm({
        recipient_email: '',
        recipient_name: '',
        permission: 'comment',
        expires_in_days: '7',
        password: '',
      })
      refreshAll()
    },
    onError: (e) => setErr(errText(e)),
  })

  const revokeShare = useMutation({
    mutationFn: (linkId: string) =>
      postJson(`/api/v1/contracts/${contractId}/share-links/${linkId}/revoke`, {}),
    onSuccess: refreshAll,
    onError: (e) => setErr(errText(e)),
  })

  const extendContract = useMutation({
    mutationFn: () => postJson(`/api/v1/contracts/${contractId}/extend`, { extension_days: 30 }),
    onSuccess: () => {
      setNotice('Contract extended by 30 days.')
      refreshAll()
    },
    onError: (e) => setErr(errText(e)),
  })

  const restorePrev = useMutation({
    mutationFn: () =>
      postJson(
        `/api/v1/contracts/${contractId}/versions/${Math.max(1, versionNo - 1)}/restore`,
        {},
      ),
    onSuccess: () => {
      setNotice(`Restored v${Math.max(1, versionNo - 1)} as a new version.`)
      refreshAll()
    },
    onError: (e) => setErr(errText(e)),
  })

  async function importDocx(file: File) {
    setErr(null)
    const fd = new FormData()
    fd.append('file', file)
    try {
      await apiFetch(`/api/v1/contracts/${contractId}/import-docx`, { method: 'POST', body: fd })
      setNotice('DOCX imported as a new version.')
      refreshAll()
    } catch (e) {
      setErr(errText(e))
    }
  }

  return (
    <div className="mt-6 space-y-6">
      {err && <Alert tone="danger">{err}</Alert>}
      {notice && <Alert tone="success">{notice}</Alert>}

      {can('contract.edit') &&
        ['draft', 'in_review', 'changes_requested', 'renewing'].includes(status) && (
          <RichContractEditor
            contractId={contractId}
            initialText={currentText}
            onSaved={refreshAll}
          />
        )}

      <Card title="Document Export, DOCX Import, Lifecycle Letters & AI Helpers">
        <div className="flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            variant="secondary"
            onClick={() =>
              void downloadFile(
                `/api/v1/contracts/${contractId}/export?fmt=pdf`,
                `contract_v${versionNo}.pdf`,
              ).catch((e) => setErr(errText(e)))
            }
          >
            Export PDF
          </Button>
          <Button
            size="sm"
            variant="secondary"
            onClick={() =>
              void downloadFile(
                `/api/v1/contracts/${contractId}/export?fmt=docx`,
                `contract_v${versionNo}.docx`,
              ).catch((e) => setErr(errText(e)))
            }
          >
            Export DOCX
          </Button>
          {status === 'executed' && (
            <Button
              size="sm"
              variant="primary"
              onClick={() =>
                void downloadFile(
                  `/api/v1/contracts/${contractId}/signed-document`,
                  'signed-contract.pdf',
                ).catch((e) => setErr(errText(e)))
              }
            >
              Download Signed PDF
            </Button>
          )}
          {versionNo > 1 && can('contract.edit') && (
            <Button size="sm" variant="ghost" onClick={() => restorePrev.mutate()}>
              Restore v{versionNo - 1}
            </Button>
          )}
          {(status === 'executed' || status === 'renewing') && can('contract.edit') && (
            <Button size="sm" variant="secondary" onClick={() => extendContract.mutate()}>
              Extend +30d
            </Button>
          )}
          <Button
            size="sm"
            variant="ghost"
            onClick={() =>
              void downloadFile(
                `/api/v1/contracts/${contractId}/letters/renewal?fmt=pdf`,
                'renewal_letter.pdf',
                { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' },
              ).catch((e) => setErr(errText(e)))
            }
          >
            Renewal Letter
          </Button>
          <Button
            size="sm"
            variant="ghost"
            onClick={() =>
              void apiFetch<{
                recommendations: { clause_type: string; reason: string }[]
                disclaimer: string
              }>(`/api/v1/contracts/${contractId}/ai/recommend-clauses`)
                .then((r) =>
                  setAiNote(
                    `${r.disclaimer} (${r.recommendations.length} recommendation(s): ${r.recommendations.map((x) => x.clause_type).join(', ') || 'none'})`,
                  ),
                )
                .catch((e) => setErr(errText(e)))
            }
          >
            AI Recommend Clauses
          </Button>
          <Button
            size="sm"
            variant="ghost"
            onClick={() =>
              void postJson<{ summary: string; disclaimer: string }>(
                `/api/v1/contracts/${contractId}/ai/simplify`,
                {},
              )
                .then((r) => setAiNote(`${r.disclaimer} ${r.summary}`))
                .catch((e) => setErr(errText(e)))
            }
          >
            AI Simplify Language
          </Button>
          {can('contract.edit') && (
            <label className="ml-auto inline-flex items-center gap-2 text-xs">
              <span>Import DOCX:</span>
              <input
                type="file"
                accept=".docx"
                onChange={(e) => {
                  const f = e.target.files?.[0]
                  if (f) void importDocx(f)
                }}
              />
            </label>
          )}
        </div>
        {aiNote && <p className="mt-3 rounded bg-amber-50 p-2 text-xs text-amber-900">{aiNote}</p>}
      </Card>

      <Card title="Redlining & Proposed Changes">
        <ul className="mb-3 space-y-2 text-sm">
          {(redlines.data?.items ?? []).map((r) => (
            <li
              key={r.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded border border-[var(--color-border)] p-2"
            >
              <div>
                <div className="font-medium">
                  {r.section_label}{' '}
                  {r.external_author_label ? (
                    <span className="text-xs text-[var(--color-ink-muted)]">
                      ({r.external_author_label})
                    </span>
                  ) : null}
                </div>
                <div className="text-xs text-rose-700 line-through">{r.original_text}</div>
                <div className="text-xs text-emerald-800">{r.proposed_text}</div>
              </div>
              <div className="flex items-center gap-2">
                <Badge
                  tone={
                    r.status === 'accepted'
                      ? 'success'
                      : r.status === 'rejected'
                        ? 'danger'
                        : 'warning'
                  }
                >
                  {r.status}
                </Badge>
                {r.status === 'pending' && mutable && can('contract.edit') && (
                  <>
                    <Button
                      size="sm"
                      onClick={() => decideRedline.mutate({ id: r.id, decision: 'accept' })}
                    >
                      Accept
                    </Button>
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => decideRedline.mutate({ id: r.id, decision: 'reject' })}
                    >
                      Reject
                    </Button>
                  </>
                )}
              </div>
            </li>
          ))}
        </ul>
        {mutable && can('contract.edit') && (
          <form
            onSubmit={(e: FormEvent) => {
              e.preventDefault()
              createRedline.mutate()
            }}
            className="grid gap-2 sm:grid-cols-3"
          >
            <Input
              label="Section"
              value={redlineForm.section_label}
              onChange={(e) => setRedlineForm((f) => ({ ...f, section_label: e.target.value }))}
            />
            <Input
              label="Original text"
              value={redlineForm.original_text}
              onChange={(e) => setRedlineForm((f) => ({ ...f, original_text: e.target.value }))}
            />
            <Input
              label="Proposed text"
              required
              value={redlineForm.proposed_text}
              onChange={(e) => setRedlineForm((f) => ({ ...f, proposed_text: e.target.value }))}
            />
            <div className="sm:col-span-3">
              <Button size="sm" type="submit">
                Propose Redline
              </Button>
            </div>
          </form>
        )}
      </Card>

      <Card title="External Counterparty Share Links">
        {createdToken && (
          <Alert tone="success">
            Share URL: <code>/shared-contract/{createdToken}</code>
          </Alert>
        )}
        <ul className="my-2 space-y-2 text-sm">
          {(shareLinks.data?.items ?? []).map((l) => (
            <li
              key={l.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded border border-[var(--color-border)] p-2"
            >
              <div>
                <span className="font-medium">{l.recipient_name}</span> ({l.recipient_email}) ·{' '}
                {l.permission} · {l.password_protected ? 'password-protected' : 'no password'} ·
                accesses: {l.access_count}
              </div>
              {l.revoked_at ? (
                <Badge tone="danger">Revoked</Badge>
              ) : (
                can('contract.edit') && (
                  <Button size="sm" variant="secondary" onClick={() => revokeShare.mutate(l.id)}>
                    Revoke
                  </Button>
                )
              )}
            </li>
          ))}
        </ul>
        {can('contract.edit') && (
          <form
            onSubmit={(e: FormEvent) => {
              e.preventDefault()
              createShare.mutate()
            }}
            className="grid gap-2 sm:grid-cols-4"
          >
            <Input
              label="Recipient name"
              required
              value={shareForm.recipient_name}
              onChange={(e) => setShareForm((f) => ({ ...f, recipient_name: e.target.value }))}
            />
            <Input
              label="Recipient email"
              type="email"
              required
              value={shareForm.recipient_email}
              onChange={(e) => setShareForm((f) => ({ ...f, recipient_email: e.target.value }))}
            />
            <Select
              label="Permission"
              value={shareForm.permission}
              onChange={(e) => setShareForm((f) => ({ ...f, permission: e.target.value }))}
            >
              <option value="view">view</option>
              <option value="comment">comment</option>
              <option value="redline">redline</option>
            </Select>
            <Input
              label="Optional password"
              type="password"
              value={shareForm.password}
              onChange={(e) => setShareForm((f) => ({ ...f, password: e.target.value }))}
            />
            <div className="sm:col-span-4">
              <Button size="sm" type="submit">
                Create Share Link
              </Button>
            </div>
          </form>
        )}
      </Card>

      <Card title="Contract Activity History">
        <ul className="max-h-48 space-y-1 overflow-auto text-xs">
          {(activity.data?.items ?? []).map((ev) => (
            <li
              key={ev.id}
              className="flex justify-between border-b border-[var(--color-border)] py-1"
            >
              <span className="font-medium">{ev.action}</span>
              <span className="text-[var(--color-ink-muted)]">{ev.occurred_at}</span>
            </li>
          ))}
        </ul>
      </Card>

      {mutable && can('contract.edit') && (
        <Card title="Metadata & Custom Fields">
          <form
            onSubmit={(e: FormEvent) => {
              e.preventDefault()
              setErr(null)
              const payload: Record<string, unknown> = {}
              if (metaForm.value_amount) payload.value_amount = Number(metaForm.value_amount)
              if (metaForm.start_on) payload.start_on = metaForm.start_on
              if (metaForm.end_on) payload.end_on = metaForm.end_on
              void Promise.all([
                Object.keys(payload).length
                  ? apiFetch(`/api/v1/contracts/${contractId}`, {
                      method: 'PUT',
                      headers: { 'Content-Type': 'application/json' },
                      body: JSON.stringify(payload),
                    })
                  : Promise.resolve(),
                metaForm.custom_key.trim()
                  ? apiFetch(`/api/v1/contracts/${contractId}/custom-fields`, {
                      method: 'PUT',
                      headers: { 'Content-Type': 'application/json' },
                      body: JSON.stringify({
                        custom_fields: { [metaForm.custom_key.trim()]: metaForm.custom_val },
                      }),
                    })
                  : Promise.resolve(),
              ])
                .then(() => {
                  setNotice('Contract metadata updated.')
                  refreshAll()
                })
                .catch((ex) => setErr(errText(ex)))
            }}
            className="grid gap-2 sm:grid-cols-3"
          >
            <Input
              label="Value amount"
              type="number"
              value={metaForm.value_amount}
              onChange={(e) => setMetaForm((f) => ({ ...f, value_amount: e.target.value }))}
            />
            <Input
              label="Start date"
              type="date"
              value={metaForm.start_on}
              onChange={(e) => setMetaForm((f) => ({ ...f, start_on: e.target.value }))}
            />
            <Input
              label="End date"
              type="date"
              value={metaForm.end_on}
              onChange={(e) => setMetaForm((f) => ({ ...f, end_on: e.target.value }))}
            />
            <Input
              label="Custom field key"
              value={metaForm.custom_key}
              onChange={(e) => setMetaForm((f) => ({ ...f, custom_key: e.target.value }))}
            />
            <Input
              label="Custom field value"
              value={metaForm.custom_val}
              onChange={(e) => setMetaForm((f) => ({ ...f, custom_val: e.target.value }))}
            />
            <div className="sm:col-span-3">
              <Button size="sm" type="submit">
                Update Metadata
              </Button>
            </div>
          </form>
        </Card>
      )}

      {['out_for_signature', 'partially_signed', 'executed'].includes(status) &&
        can('contract.send_for_signature') && (
          <Card title="Witness Attestation">
            <form
              onSubmit={(e: FormEvent) => {
                e.preventDefault()
                setErr(null)
                void postJson(`/api/v1/contracts/${contractId}/witness-attest`, witnessForm)
                  .then(() => {
                    setWitnessForm({ witness_name: '', witness_email: '', statement: '' })
                    setNotice('Witness attestation recorded.')
                    refreshAll()
                  })
                  .catch((ex) => setErr(errText(ex)))
              }}
              className="grid gap-2 sm:grid-cols-3"
            >
              <Input
                label="Witness name"
                required
                value={witnessForm.witness_name}
                onChange={(e) => setWitnessForm((f) => ({ ...f, witness_name: e.target.value }))}
              />
              <Input
                label="Witness email"
                type="email"
                required
                value={witnessForm.witness_email}
                onChange={(e) => setWitnessForm((f) => ({ ...f, witness_email: e.target.value }))}
              />
              <Input
                label="Attestation statement"
                required
                value={witnessForm.statement}
                onChange={(e) => setWitnessForm((f) => ({ ...f, statement: e.target.value }))}
              />
              <div className="sm:col-span-3">
                <Button size="sm" type="submit">
                  Record Witness Attestation
                </Button>
              </div>
            </form>
          </Card>
        )}
    </div>
  )
}
