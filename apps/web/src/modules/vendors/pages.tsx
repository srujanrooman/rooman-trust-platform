import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link, Navigate, useParams } from 'react-router-dom'
import { apiFetch, ApiError, API_BASE_URL, getAccessToken, postJson } from '../../services/api'
import { useAuth } from '../../services/auth'
import {
  Alert,
  Badge,
  Button,
  Card,
  IconVendors,
  Input,
  PageHeader,
  Select,
  StatCard,
  Table,
  TableContainer,
  Td,
  Th,
  type BadgeTone,
} from '../../shared/theme'

interface ChecklistItem {
  requirement_key: string
  label: string
  mandatory: boolean
  status: string
  document_id: string | null
  expires_on: string | null
  note: string | null
}
interface Vendor {
  id: string
  legal_name: string
  category: string | null
  country: string | null
  status: string
  status_reason: string | null
  tax_id_last4: string | null
  risk_tier?: string | null
  contact: { name: string; email: string } | null
  checklist?: ChecklistItem[]
}
interface Doc {
  id: string
  doc_type: string
  filename: string
  status: string
  scan_result: string | null
  analysis_status: string
}
interface Suggestion {
  id: string
  kind: string
  value: string | null
  severity: string
  confidence: number
  evidence: string | null
  method: string
  status: string
}
interface Risk {
  score: number
  tier: string
  advisory: boolean
  factors: { factor: string; points: number; detail: string }[]
}
interface Gaps {
  missing_documents: string[]
  expired_documents: string[]
  expiring_soon: string[]
  missing_profile_fields: string[]
}

const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

function statusTone(status: string): BadgeTone {
  if (['active', 'verified', 'approved', 'accepted', 'released', 'low'].includes(status)) {
    return 'success'
  }
  if (['rejected', 'suspended', 'high', 'archived'].includes(status)) {
    return 'danger'
  }
  if (['changes_requested', 'in_review', 'pending', 'medium'].includes(status)) {
    return 'warning'
  }
  if (['invited', 'onboarding', 'submitted'].includes(status)) {
    return 'info'
  }
  return 'neutral'
}

function Err({ error }: { error: unknown }) {
  return error ? (
    <Alert tone="danger" className="mb-4">
      {errText(error)}
    </Alert>
  ) : null
}

export function VendorsPage() {
  const { can, state } = useAuth()
  const qc = useQueryClient()
  const vendors = useQuery({
    queryKey: ['vendors'],
    queryFn: () => apiFetch<{ items: Vendor[] }>('/api/v1/vendors'),
    enabled: can('vendor.read'),
  })
  const dash = useQuery({
    queryKey: ['vendor-dashboard'],
    queryFn: () =>
      apiFetch<{ by_status: Record<string, number>; awaiting_review: number }>(
        '/api/v1/vendors/dashboard',
      ),
    enabled: can('vendor.manage') || can('vendor.verify'),
  })
  const [form, setForm] = useState({
    legal_name: '',
    contact_name: '',
    contact_email: '',
    country: '',
    category: '',
  })
  const create = useMutation({
    mutationFn: () =>
      postJson<Vendor>('/api/v1/vendors', {
        ...form,
        country: form.country || undefined,
        category: form.category || undefined,
      }),
    onSuccess: () => {
      setForm({ legal_name: '', contact_name: '', contact_email: '', country: '', category: '' })
      void qc.invalidateQueries({ queryKey: ['vendors'] })
      void qc.invalidateQueries({ queryKey: ['vendor-dashboard'] })
    },
  })
  if (!can('vendor.read')) return <Alert tone="danger">You do not have access to vendors.</Alert>
  const isVendorUser =
    state.status === 'authenticated' && !can('vendor.manage') && !can('vendor.verify')
  const items = vendors.data?.items ?? []
  if (isVendorUser && items.length === 1)
    return <Navigate to={`/vendors/${items[0]!.id}`} replace />
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setForm((f) => ({ ...f, [k]: e.target.value }))
  const submit = (e: FormEvent) => {
    e.preventDefault()
    create.mutate()
  }
  const activeVendorsCount =
    dash.data?.by_status?.active ?? items.filter((v) => v.status === 'active').length
  return (
    <section className="mx-auto max-w-7xl space-y-6">
      <PageHeader
        eyebrow="Rooman Trust · Third-Party Risk"
        title="Vendors"
        description="Manage vendor onboarding, verification checklists, and risk posture."
      />

      {dash.data ? (
        <div className="grid gap-4 sm:grid-cols-3" aria-live="polite">
          <StatCard
            label="Total Vendors"
            value={items.length}
            hint={
              Object.entries(dash.data.by_status)
                .map(([k, v]) => `${k}: ${v}`)
                .join(' · ') || 'no vendors yet'
            }
            accent="blue"
            icon={<IconVendors className="h-5 w-5" />}
          />
          <StatCard
            label="Active Vendors"
            value={activeVendorsCount}
            hint="Verified & contract-eligible"
            accent="success"
          />
          <StatCard
            label="Awaiting review"
            value={dash.data.awaiting_review}
            hint="Pending compliance verification"
            accent="warning"
          />
        </div>
      ) : null}

      <Err error={vendors.error ?? create.error} />

      {can('vendor.manage') ? (
        <Card className="max-w-3xl">
          <form onSubmit={submit} className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <h2 className="text-base font-semibold text-[var(--color-ink)] sm:col-span-2">
              Add a vendor
            </h2>
            {(
              [
                ['legal_name', 'Legal name', true],
                ['contact_name', 'Contact name', true],
                ['contact_email', 'Contact email', true],
                ['country', 'Country (2-letter code)', false],
                ['category', 'Category', false],
              ] as const
            ).map(([k, label, req]) => (
              <Input
                key={k}
                label={label}
                value={form[k]}
                required={req}
                type={k === 'contact_email' ? 'email' : 'text'}
                maxLength={k === 'country' ? 2 : undefined}
                onChange={set(k)}
              />
            ))}
            <div className="sm:col-span-2">
              <Button type="submit" disabled={create.isPending}>
                Create vendor
              </Button>
            </div>
          </form>
        </Card>
      ) : null}

      <TableContainer>
        <Table>
          <caption className="px-4 pt-4 pb-2 text-left text-base font-semibold text-[var(--color-ink)]">
            Vendor list
          </caption>
          <thead>
            <tr>
              <Th>Name</Th>
              <Th>Status</Th>
              <Th>Contact</Th>
            </tr>
          </thead>
          <tbody>
            {items.map((v) => (
              <tr key={v.id} className="hover:bg-[var(--color-surface)]">
                <Td className="font-medium">
                  <Link className="text-[var(--color-link)] underline" to={`/vendors/${v.id}`}>
                    {v.legal_name}
                  </Link>
                </Td>
                <Td>
                  <Badge tone={statusTone(v.status)}>{v.status}</Badge>
                </Td>
                <Td className="text-[var(--color-ink-muted)]">{v.contact?.email}</Td>
              </tr>
            ))}
          </tbody>
        </Table>
      </TableContainer>
    </section>
  )
}

export function VendorDetailPage() {
  const { id = '' } = useParams()
  const { can } = useAuth()
  const qc = useQueryClient()
  const base = `/api/v1/vendors/${id}`
  const vendor = useQuery({ queryKey: ['vendor', id], queryFn: () => apiFetch<Vendor>(base) })
  const docs = useQuery({
    queryKey: ['vendor-docs', id],
    queryFn: () => apiFetch<{ items: Doc[] }>(`${base}/documents`),
  })
  const gaps = useQuery({
    queryKey: ['vendor-gaps', id],
    queryFn: () => apiFetch<Gaps>(`${base}/gaps`),
  })
  const sugg = useQuery({
    queryKey: ['vendor-sugg', id],
    queryFn: () => apiFetch<{ items: Suggestion[] }>(`${base}/ai-suggestions`),
    enabled: can('ai.job.read'),
  })
  const [risk, setRisk] = useState<Risk | null>(null)
  const [reason, setReason] = useState('')
  const [riskTier, setRiskTier] = useState('low')
  const [taxId, setTaxId] = useState('')
  const [docType, setDocType] = useState('business_registration')

  const refresh = () =>
    void qc.invalidateQueries({ predicate: (q) => String(q.queryKey[0]).startsWith('vendor') })
  const action = useMutation({
    mutationFn: (a: string) =>
      postJson(`${base}/onboarding/${a}`, { reason: reason || undefined, risk_tier: riskTier }),
    onSuccess: () => {
      setReason('')
      refresh()
    },
  })
  const save = useMutation({
    mutationFn: () => apiFetch(base, { method: 'PUT', body: JSON.stringify({ tax_id: taxId }) }),
    onSuccess: () => {
      setTaxId('')
      refresh()
    },
  })
  const upload = useMutation({
    mutationFn: async (file: File) => {
      const body = new FormData()
      body.append('doc_type', docType)
      body.append('file', file)
      // multipart: let the browser set the boundary header (apiFetch only sets JSON when body is a string)
      const res = await fetch(`${API_BASE_URL}${base}/documents`, {
        method: 'POST',
        body,
        credentials: 'include',
        headers: { Authorization: `Bearer ${getAccessToken() ?? ''}` },
      })
      if (!res.ok) {
        const p = (await res.json().catch(() => ({}))) as { detail?: string; title?: string }
        throw new ApiError(
          res.status,
          typeof p.detail === 'string' ? p.detail : (p.title ?? 'Upload failed'),
        )
      }
    },
    onSuccess: refresh,
  })
  const verify = useMutation({
    mutationFn: (v: { key: string; status: string }) =>
      apiFetch(`${base}/checklist/${v.key}`, {
        method: 'PUT',
        body: JSON.stringify({ status: v.status, note: reason || undefined }),
      }),
    onSuccess: refresh,
  })
  const review = useMutation({
    mutationFn: (v: { sid: string; decision: string }) =>
      postJson(`/api/v1/ai-suggestions/${v.sid}/review`, { decision: v.decision }),
    onSuccess: refresh,
  })
  const assess = useMutation({
    mutationFn: () => postJson<Risk>(`${base}/risk-assessment`),
    onSuccess: setRisk,
  })
  const invite = useMutation({ mutationFn: () => postJson(`${base}/invite`), onSuccess: refresh })

  const v = vendor.data
  if (vendor.isError) return <Alert tone="danger">{errText(vendor.error)}</Alert>
  if (!v) return <p className="text-sm text-[var(--color-ink-muted)]">Loading…</p>
  const isVendorSide = !can('vendor.manage') && !can('vendor.verify')
  const editable = isVendorSide
    ? ['invited', 'onboarding', 'changes_requested'].includes(v.status)
    : v.status !== 'archived'
  const err =
    action.error ?? save.error ?? upload.error ?? verify.error ?? review.error ?? invite.error

  const internalActions: [string, string, string][] = [
    ['start-review', 'Start review', 'vendor.verify'],
    ['request-changes', 'Request changes', 'vendor.verify'],
    ['reject', 'Reject', 'vendor.verify'],
    ['approve', 'Approve', 'vendor.approve'],
    ['suspend', 'Suspend', 'vendor.approve'],
    ['reinstate', 'Reinstate', 'vendor.approve'],
    ['archive', 'Archive', 'vendor.approve'],
  ]

  return (
    <section className="mx-auto max-w-6xl space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-[var(--color-ink)]">{v.legal_name}</h1>
        <p className="mt-2 flex flex-wrap items-center gap-2 text-sm text-[var(--color-ink-muted)]">
          <span>Status:</span> <Badge tone={statusTone(v.status)}>{v.status}</Badge>
          {v.risk_tier ? (
            <>
              <span>Risk tier:</span> <Badge tone={statusTone(v.risk_tier)}>{v.risk_tier}</Badge>
            </>
          ) : null}
          {v.tax_id_last4 ? (
            <span className="tabular-nums">· Tax ID ending {v.tax_id_last4}</span>
          ) : null}
        </p>
      </div>

      {v.status_reason ? <Alert tone="warning">Reviewer note: {v.status_reason}</Alert> : null}
      <Err error={err} />

      {gaps.data &&
      (gaps.data.missing_documents.length > 0 || gaps.data.missing_profile_fields.length > 0) ? (
        <Card aria-label="Missing information">
          <h2 className="mb-2 text-base font-semibold text-[var(--color-ink)]">Still missing</h2>
          <ul className="list-disc space-y-1 pl-5 text-sm text-[var(--color-ink-muted)]">
            {gaps.data.missing_profile_fields.map((f) => (
              <li key={f}>Profile: {f.replace('_', ' ')}</li>
            ))}
            {gaps.data.missing_documents.map((f) => (
              <li key={f}>Document: {f.replace(/_/g, ' ')}</li>
            ))}
          </ul>
        </Card>
      ) : null}

      {can('vendor.manage') && v.status === 'draft' ? (
        <div>
          <Button onClick={() => invite.mutate()}>Send invitation to {v.contact?.email}</Button>
        </div>
      ) : null}
      {can('vendor.manage') && v.status === 'invited' ? (
        <div>
          <Button variant="secondary" onClick={() => invite.mutate()}>
            Resend invitation
          </Button>
        </div>
      ) : null}

      {editable ? (
        <Card>
          <form
            className="flex flex-wrap items-end gap-3"
            onSubmit={(e) => {
              e.preventDefault()
              save.mutate()
            }}
          >
            <Input
              label="Tax identifier"
              value={taxId}
              onChange={(e) => setTaxId(e.target.value)}
              required
            />
            <Button type="submit" variant="secondary">
              Save
            </Button>
          </form>
        </Card>
      ) : null}

      <div className="space-y-2">
        <h2 className="text-base font-semibold text-[var(--color-ink)]">Checklist</h2>
        <TableContainer>
          <Table>
            <tbody>
              {v.checklist?.map((i) => (
                <tr key={i.requirement_key} className="hover:bg-[var(--color-surface)]">
                  <Td className="font-medium">
                    {i.label} {i.mandatory ? <Badge tone="neutral">required</Badge> : null}
                  </Td>
                  <Td>
                    <Badge tone={statusTone(i.status)}>{i.status}</Badge>
                  </Td>
                  <Td className="tabular-nums text-[var(--color-ink-muted)]">
                    {i.expires_on ? `expires ${i.expires_on}` : ''}
                  </Td>
                  <Td>
                    {can('vendor.verify') && i.status === 'submitted' ? (
                      <button
                        type="button"
                        className="text-sm font-medium text-[var(--color-link)] underline"
                        onClick={() =>
                          verify.mutate({ key: i.requirement_key, status: 'verified' })
                        }
                      >
                        Verify {i.label}
                      </button>
                    ) : null}
                  </Td>
                </tr>
              ))}
            </tbody>
          </Table>
        </TableContainer>
      </div>

      {editable && can('vendor.document.upload') ? (
        <Card>
          <div className="flex flex-wrap items-end gap-4">
            <Select
              label="Document type"
              value={docType}
              onChange={(e) => setDocType(e.target.value)}
            >
              {v.checklist?.map((i) => (
                <option key={i.requirement_key} value={i.requirement_key}>
                  {i.label}
                </option>
              ))}
            </Select>
            <label className="space-y-1.5 text-sm">
              <span className="block font-medium text-[var(--color-ink)]">
                File (PDF, PNG, JPEG or text, max 10 MB)
              </span>
              <input
                type="file"
                accept=".pdf,.png,.jpg,.jpeg,.txt"
                className="block text-sm text-[var(--color-ink-muted)]"
                onChange={(e) => {
                  const f = e.target.files?.[0]
                  if (f) upload.mutate(f)
                  e.target.value = ''
                }}
              />
            </label>
          </div>
        </Card>
      ) : null}

      <TableContainer>
        <Table>
          <caption className="px-4 pt-4 pb-2 text-left text-base font-semibold text-[var(--color-ink)]">
            Documents
          </caption>
          <tbody>
            {docs.data?.items.map((d) => (
              <tr key={d.id} className="hover:bg-[var(--color-surface)]">
                <Td className="font-medium">{d.filename}</Td>
                <Td>{d.doc_type.replace(/_/g, ' ')}</Td>
                <Td>
                  <Badge tone={statusTone(d.status)}>{d.status}</Badge>
                </Td>
                <Td className="text-xs text-[var(--color-ink-muted)]">
                  {d.status === 'rejected' ? d.scan_result : d.analysis_status}
                </Td>
              </tr>
            ))}
          </tbody>
        </Table>
      </TableContainer>

      {can('ai.job.read') ? (
        <Card className="space-y-3">
          <div>
            <h2 className="text-base font-semibold text-[var(--color-ink)]">
              Document analysis (advisory)
            </h2>
            <p className="mt-1 text-xs text-[var(--color-ink-muted)]">
              Suggestions come from deterministic rules, not a language model. Nothing is applied
              until you accept it.
            </p>
          </div>
          <ul className="space-y-2">
            {sugg.data?.items.map((s) => (
              <li
                key={s.id}
                className="rounded-[var(--radius-control)] border border-[var(--color-border)] bg-[var(--color-surface)] p-3 text-sm"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <strong>{s.kind.replace(/_/g, ' ')}</strong>
                  {s.value ? <span>: {s.value}</span> : null}
                  <Badge tone={statusTone(s.severity)}>{s.severity}</Badge>
                  <Badge tone={statusTone(s.status)}>{s.status}</Badge>
                </div>
                {s.evidence ? (
                  <div className="mt-1 text-xs text-[var(--color-ink-muted)]">“{s.evidence}”</div>
                ) : null}
                {s.status === 'pending' && can('ai.result.review') ? (
                  <div className="mt-2 flex gap-3">
                    <button
                      type="button"
                      className="text-sm font-medium text-[var(--color-link)] underline"
                      onClick={() => review.mutate({ sid: s.id, decision: 'accept' })}
                    >
                      Accept
                    </button>
                    <button
                      type="button"
                      className="text-sm font-medium text-[var(--color-danger-fg)] underline"
                      onClick={() => review.mutate({ sid: s.id, decision: 'reject' })}
                    >
                      Dismiss
                    </button>
                  </div>
                ) : null}
              </li>
            ))}
          </ul>
        </Card>
      ) : null}

      {can('vendor.verify') ? (
        <Card className="space-y-3 text-sm">
          <div>
            <Button variant="secondary" size="sm" onClick={() => assess.mutate()}>
              Run risk assessment
            </Button>
          </div>
          {risk ? (
            <div aria-live="polite" className="space-y-2">
              <p className="tabular-nums">
                Suggested tier: <strong>{risk.tier}</strong> (score {risk.score}, advisory — you
                decide the final tier)
              </p>
              <ul className="list-disc space-y-1 pl-5 text-[var(--color-ink-muted)]">
                {risk.factors.map((f) => (
                  <li key={f.factor}>
                    {f.factor.replace(/_/g, ' ')} (+{f.points}): {f.detail}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </Card>
      ) : null}

      {isVendorSide && ['onboarding', 'changes_requested'].includes(v.status) ? (
        <div>
          <Button onClick={() => action.mutate('submit')}>Submit for review</Button>
        </div>
      ) : null}

      {!isVendorSide ? (
        <Card className="space-y-4">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <Input
              label="Reason / note"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
            <Select
              label="Final risk tier"
              value={riskTier}
              onChange={(e) => setRiskTier(e.target.value)}
            >
              <option>low</option>
              <option>medium</option>
              <option>high</option>
            </Select>
          </div>
          <div className="flex flex-wrap gap-2">
            {internalActions
              .filter(([, , perm]) => can(perm))
              .map(([a, label]) => (
                <Button
                  key={a}
                  variant={a === 'approve' ? 'primary' : a === 'reject' ? 'danger' : 'secondary'}
                  size="sm"
                  onClick={() => action.mutate(a)}
                >
                  {label}
                </Button>
              ))}
          </div>
        </Card>
      ) : null}
    </section>
  )
}
