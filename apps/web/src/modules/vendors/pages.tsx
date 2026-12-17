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

      {can('vendor.read') && (
        <Card className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-base font-semibold text-[var(--color-ink)]">
              Directory Tools &amp; Bulk Operations
            </h2>
            <div className="flex flex-wrap gap-2">
              <Button
                type="button"
                variant="secondary"
                size="sm"
                onClick={() => {
                  const tok = getAccessToken()
                  void fetch(`${API_BASE_URL}/api/v1/vendors/export`, {
                    headers: tok ? { Authorization: `Bearer ${tok}` } : {},
                    credentials: 'include',
                  })
                    .then((r) => r.blob())
                    .then((blob) => {
                      const url = URL.createObjectURL(blob)
                      const a = document.createElement('a')
                      a.href = url
                      a.download = 'vendors-export.csv'
                      a.click()
                      URL.revokeObjectURL(url)
                    })
                }}
              >
                Export CSV
              </Button>
            </div>
          </div>
          {can('vendor.manage') && (
            <BulkVendorImport onDone={() => void qc.invalidateQueries({ queryKey: ['vendors'] })} />
          )}
        </Card>
      )}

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
  const proposeAgent = useMutation({
    mutationFn: () =>
      postJson<{ plan: { id: string } | null; existing_plan_id: string | null; message: string }>(
        '/api/v1/ai/agents/vendor-onboarding/propose',
        { vendor_id: id },
      ),
  })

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
    ['submit-internal', 'Submit for review', 'vendor.manage'],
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
            {can('ai.plan.create') ? (
              <Button
                variant="secondary"
                size="sm"
                className="ml-2"
                disabled={proposeAgent.isPending}
                onClick={() => proposeAgent.mutate()}
              >
                Propose onboarding follow-ups (AI)
              </Button>
            ) : null}
          </div>
          {proposeAgent.isError ? <Alert tone="danger">{errText(proposeAgent.error)}</Alert> : null}
          {proposeAgent.data ? (
            <p role="status" className="text-[var(--color-ink-muted)]">
              {proposeAgent.data.message}{' '}
              {proposeAgent.data.plan || proposeAgent.data.existing_plan_id ? (
                <Link className="underline" to="/ai-review/plans">
                  Review it in Action Plans
                </Link>
              ) : null}
            </p>
          ) : null}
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

      {!isVendorSide && can('vendor.read') ? <VendorEnterprisePanels vendorId={v.id} /> : null}
    </section>
  )
}

function BulkVendorImport({ onDone }: { onDone: () => void }) {
  const [csvText, setCsvText] = useState('')
  const [result, setResult] = useState<string | null>(null)
  const mut = useMutation({
    mutationFn: () =>
      postJson<{ imported: number; skipped_duplicates: number; errors: unknown[] }>(
        '/api/v1/vendors/import',
        { csv_text: csvText },
      ),
    onSuccess: (res) => {
      setResult(
        `Imported ${res.imported}, skipped ${res.skipped_duplicates} duplicates, ${res.errors.length} errors.`,
      )
      setCsvText('')
      onDone()
    },
  })
  return (
    <form
      className="space-y-2 border-t border-[var(--color-border)] pt-3"
      onSubmit={(e) => {
        e.preventDefault()
        mut.mutate()
      }}
    >
      <label className="block text-xs font-medium text-[var(--color-ink-muted)]">
        Bulk CSV Import (headers: legal_name,contact_name,contact_email,category,country)
      </label>
      <textarea
        className="w-full rounded-[var(--radius-input)] border border-[var(--color-border)] bg-[var(--color-surface)] p-2 text-xs font-mono"
        rows={2}
        value={csvText}
        onChange={(e) => setCsvText(e.target.value)}
        placeholder="legal_name,contact_name,contact_email,category,country"
      />
      <div className="flex items-center gap-3">
        <Button
          type="submit"
          size="sm"
          variant="secondary"
          disabled={!csvText.trim() || mut.isPending}
        >
          Import CSV
        </Button>
        {result && <span className="text-xs text-[var(--color-success-fg)]">{result}</span>}
        {mut.error && (
          <span className="text-xs text-[var(--color-danger-fg)]">{errText(mut.error)}</span>
        )}
      </div>
    </form>
  )
}

function VendorEnterprisePanels({ vendorId }: { vendorId: string }) {
  const { can } = useAuth()
  const qc = useQueryClient()
  const [tab, setTab] = useState<'assessments' | 'risk' | 'contracts' | 'incidents' | 'contacts'>(
    'assessments',
  )

  const assessments = useQuery({
    queryKey: ['vendor-assessments', vendorId],
    queryFn: () =>
      apiFetch<{
        items: {
          id: string
          domain: string
          title: string
          status: string
          version_no: number
          due_on: string | null
          reviewer_comment: string | null
        }[]
      }>(`/api/v1/vendors/${vendorId}/assessments`),
  })
  const remediations = useQuery({
    queryKey: ['vendor-remediations', vendorId],
    queryFn: () =>
      apiFetch<{
        items: {
          id: string
          title: string
          severity: string
          status: string
          due_on: string | null
        }[]
      }>(`/api/v1/vendors/${vendorId}/remediations`),
  })
  const contracts = useQuery({
    queryKey: ['vendor-contracts', vendorId],
    queryFn: () =>
      apiFetch<{
        items: { id: string; title: string; status: string; end_on: string | null }[]
      }>(`/api/v1/vendors/${vendorId}/contracts`),
  })
  const incidents = useQuery({
    queryKey: ['vendor-incidents', vendorId],
    queryFn: () =>
      apiFetch<{
        items: {
          id: string
          title: string
          severity: string
          status: string
          sla_breach: boolean
          reported_on: string
        }[]
      }>(`/api/v1/vendors/${vendorId}/incidents`),
  })
  const contacts = useQuery({
    queryKey: ['vendor-contacts', vendorId],
    queryFn: () =>
      apiFetch<{
        items: {
          id: string
          name: string
          email: string
          phone: string | null
          is_primary: boolean
        }[]
      }>(`/api/v1/vendors/${vendorId}/contacts`),
  })
  const timeline = useQuery({
    queryKey: ['vendor-timeline', vendorId],
    queryFn: () =>
      apiFetch<{ items: { id: string; action: string; outcome: string; occurred_at: string }[] }>(
        `/api/v1/vendors/${vendorId}/timeline`,
      ),
  })

  // Forms / states for enterprise actions
  const [ddTitle, setDdTitle] = useState('')
  const [ddDomain, setDdDomain] = useState('security')
  const assignDd = useMutation({
    mutationFn: () =>
      postJson(`/api/v1/vendors/${vendorId}/assessments`, { title: ddTitle, domain: ddDomain }),
    onSuccess: () => {
      setDdTitle('')
      void qc.invalidateQueries({ queryKey: ['vendor-assessments', vendorId] })
    },
  })
  const reviewDd = useMutation({
    mutationFn: ({ id, decision }: { id: string; decision: string }) =>
      postJson(`/api/v1/vendors/${vendorId}/assessments/${id}/review`, { decision }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['vendor-assessments', vendorId] }),
  })

  const [likelihood, setLikelihood] = useState(3)
  const [impact, setImpact] = useState(3)
  const [entRiskResult, setEntRiskResult] = useState<{
    id: string
    inherent_score: number
    residual_score: number
    tier: string
  } | null>(null)
  const runEntRisk = useMutation({
    mutationFn: () =>
      postJson<{ id: string; inherent_score: number; residual_score: number; tier: string }>(
        `/api/v1/vendors/${vendorId}/enterprise-risk`,
        { likelihood, impact },
      ),
    onSuccess: (res) => {
      setEntRiskResult(res)
      void qc.invalidateQueries({ queryKey: ['vendor', vendorId] })
    },
  })

  const [remTitle, setRemTitle] = useState('')
  const addRem = useMutation({
    mutationFn: () =>
      postJson(`/api/v1/vendors/${vendorId}/remediations`, { title: remTitle, severity: 'high' }),
    onSuccess: () => {
      setRemTitle('')
      void qc.invalidateQueries({ queryKey: ['vendor-remediations', vendorId] })
    },
  })
  const closeRem = useMutation({
    mutationFn: (id: string) =>
      apiFetch(`/api/v1/vendors/${vendorId}/remediations/${id}`, {
        method: 'PATCH',
        body: JSON.stringify({ status: 'mitigated' }),
      }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['vendor-remediations', vendorId] }),
  })

  const [incTitle, setIncTitle] = useState('')
  const addInc = useMutation({
    mutationFn: () =>
      postJson(`/api/v1/vendors/${vendorId}/incidents`, { title: incTitle, severity: 'high' }),
    onSuccess: () => {
      setIncTitle('')
      void qc.invalidateQueries({ queryKey: ['vendor-incidents', vendorId] })
    },
  })

  const [cName, setCName] = useState('')
  const [cEmail, setCEmail] = useState('')
  const addContact = useMutation({
    mutationFn: () =>
      postJson(`/api/v1/vendors/${vendorId}/contacts`, { name: cName, email: cEmail }),
    onSuccess: () => {
      setCName('')
      setCEmail('')
      void qc.invalidateQueries({ queryKey: ['vendor-contacts', vendorId] })
    },
  })

  const [offboardReason, setOffboardReason] = useState('')
  const offboardMut = useMutation({
    mutationFn: () => postJson(`/api/v1/vendors/${vendorId}/offboard`, { reason: offboardReason }),
    onSuccess: () => {
      setOffboardReason('')
      void qc.invalidateQueries({ queryKey: ['vendor', vendorId] })
      void qc.invalidateQueries({ queryKey: ['vendor-timeline', vendorId] })
    },
  })

  return (
    <Card className="space-y-4">
      <div className="flex flex-wrap gap-2 border-b border-[var(--color-border)] pb-3">
        {(
          [
            ['assessments', 'Due Diligence'],
            ['risk', 'Risk Matrix & Remediations'],
            ['contracts', 'Contracts'],
            ['incidents', 'Incidents & Timeline'],
            ['contacts', 'Contacts & Offboarding'],
          ] as const
        ).map(([k, label]) => (
          <Button
            key={k}
            type="button"
            size="sm"
            variant={tab === k ? 'primary' : 'secondary'}
            onClick={() => setTab(k)}
          >
            {label}
          </Button>
        ))}
      </div>

      {tab === 'assessments' && (
        <div className="space-y-4">
          {can('vendor.verify') && (
            <form
              className="flex flex-wrap items-end gap-2"
              onSubmit={(e) => {
                e.preventDefault()
                assignDd.mutate()
              }}
            >
              <Input
                label="Assessment Title"
                value={ddTitle}
                onChange={(e) => setDdTitle(e.target.value)}
                required
              />
              <Select label="Domain" value={ddDomain} onChange={(e) => setDdDomain(e.target.value)}>
                <option value="security">security</option>
                <option value="privacy">privacy</option>
                <option value="legal">legal</option>
                <option value="financial">financial</option>
                <option value="operational">operational</option>
              </Select>
              <Button type="submit" size="sm" disabled={assignDd.isPending}>
                Assign Assessment
              </Button>
            </form>
          )}
          <div className="divide-y divide-[var(--color-border)] text-sm">
            {assessments.data?.items.map((a) => (
              <div key={a.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                <div>
                  <span className="font-medium">{a.title}</span>{' '}
                  <Badge tone="neutral">{a.domain}</Badge>{' '}
                  <Badge tone={statusTone(a.status)}>{a.status}</Badge> (v{a.version_no})
                </div>
                {can('vendor.verify') && a.status === 'assigned' && (
                  <div className="flex gap-2">
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => reviewDd.mutate({ id: a.id, decision: 'approved' })}
                    >
                      Approve
                    </Button>
                    <Button
                      size="sm"
                      variant="danger"
                      onClick={() => reviewDd.mutate({ id: a.id, decision: 'rejected' })}
                    >
                      Reject
                    </Button>
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === 'risk' && (
        <div className="space-y-4">
          {can('vendor.verify') && (
            <div className="flex flex-wrap items-end gap-3">
              <Select
                label="Likelihood (1-5)"
                value={String(likelihood)}
                onChange={(e) => setLikelihood(Number(e.target.value))}
              >
                {[1, 2, 3, 4, 5].map((n) => (
                  <option key={n} value={n}>
                    {n}
                  </option>
                ))}
              </Select>
              <Select
                label="Impact (1-5)"
                value={String(impact)}
                onChange={(e) => setImpact(Number(e.target.value))}
              >
                {[1, 2, 3, 4, 5].map((n) => (
                  <option key={n} value={n}>
                    {n}
                  </option>
                ))}
              </Select>
              <Button type="button" size="sm" onClick={() => runEntRisk.mutate()}>
                Compute Weighted Risk
              </Button>
              {entRiskResult && (
                <span className="text-xs font-medium">
                  Inherent: {entRiskResult.inherent_score} · Residual:{' '}
                  {entRiskResult.residual_score} ({entRiskResult.tier})
                </span>
              )}
            </div>
          )}

          {can('vendor.verify') && (
            <form
              className="flex flex-wrap items-end gap-2 border-t border-[var(--color-border)] pt-3"
              onSubmit={(e) => {
                e.preventDefault()
                addRem.mutate()
              }}
            >
              <Input
                label="New Remediation Task"
                value={remTitle}
                onChange={(e) => setRemTitle(e.target.value)}
                required
              />
              <Button type="submit" size="sm" variant="secondary">
                Add Remediation
              </Button>
            </form>
          )}
          <div className="divide-y divide-[var(--color-border)] text-sm">
            {remediations.data?.items.map((r) => (
              <div key={r.id} className="flex items-center justify-between py-2">
                <div>
                  <span className="font-medium">{r.title}</span>{' '}
                  <Badge tone="warning">{r.severity}</Badge>{' '}
                  <Badge tone={r.status === 'mitigated' ? 'success' : 'neutral'}>{r.status}</Badge>
                </div>
                {can('vendor.verify') && r.status === 'open' && (
                  <Button size="sm" variant="secondary" onClick={() => closeRem.mutate(r.id)}>
                    Mark Mitigated
                  </Button>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === 'contracts' && (
        <div className="divide-y divide-[var(--color-border)] text-sm">
          {(contracts.data?.items.length ?? 0) === 0 ? (
            <p className="text-[var(--color-ink-muted)]">No linked contracts.</p>
          ) : (
            contracts.data?.items.map((c) => (
              <Link
                key={c.id}
                to={`/contracts/${c.id}`}
                className="flex items-center justify-between py-2 hover:underline"
              >
                <span className="font-medium">{c.title}</span>
                <Badge tone="neutral">{c.status}</Badge>
              </Link>
            ))
          )}
        </div>
      )}

      {tab === 'incidents' && (
        <div className="space-y-4">
          {can('vendor.verify') && (
            <form
              className="flex flex-wrap items-end gap-2"
              onSubmit={(e) => {
                e.preventDefault()
                addInc.mutate()
              }}
            >
              <Input
                label="Report Vendor Incident"
                value={incTitle}
                onChange={(e) => setIncTitle(e.target.value)}
                required
              />
              <Button type="submit" size="sm" variant="danger">
                Report Incident
              </Button>
            </form>
          )}
          <div className="divide-y divide-[var(--color-border)] text-sm">
            {incidents.data?.items.map((i) => (
              <div key={i.id} className="flex items-center justify-between py-2">
                <span>
                  {i.title} ({i.reported_on})
                </span>
                <Badge tone="danger">{i.severity}</Badge>
              </div>
            ))}
          </div>
          <div className="border-t border-[var(--color-border)] pt-3">
            <h3 className="mb-2 text-xs font-semibold uppercase text-[var(--color-ink-muted)]">
              Relationship Timeline
            </h3>
            <div className="space-y-1 text-xs">
              {timeline.data?.items.slice(0, 8).map((ev) => (
                <div key={ev.id} className="flex justify-between">
                  <span>{ev.action}</span>
                  <span className="text-[var(--color-ink-muted)]">
                    {new Date(ev.occurred_at).toLocaleString()}
                  </span>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {tab === 'contacts' && (
        <div className="space-y-4">
          {can('vendor.profile.update') && (
            <form
              className="flex flex-wrap items-end gap-2"
              onSubmit={(e) => {
                e.preventDefault()
                addContact.mutate()
              }}
            >
              <Input
                label="Contact Name"
                value={cName}
                onChange={(e) => setCName(e.target.value)}
                required
              />
              <Input
                label="Contact Email"
                type="email"
                value={cEmail}
                onChange={(e) => setCEmail(e.target.value)}
                required
              />
              <Button type="submit" size="sm" variant="secondary">
                Add Contact
              </Button>
            </form>
          )}
          <div className="divide-y divide-[var(--color-border)] text-sm">
            {contacts.data?.items.map((c) => (
              <div key={c.id} className="flex items-center justify-between py-2">
                <span>
                  {c.name} ({c.email})
                </span>
                {c.is_primary && <Badge tone="info">Primary</Badge>}
              </div>
            ))}
          </div>
          {can('vendor.approve') && (
            <form
              className="flex flex-wrap items-end gap-2 border-t border-[var(--color-border)] pt-3"
              onSubmit={(e) => {
                e.preventDefault()
                offboardMut.mutate()
              }}
            >
              <Input
                label="Offboarding Reason (min 5 chars)"
                value={offboardReason}
                onChange={(e) => setOffboardReason(e.target.value)}
                minLength={5}
                required
              />
              <Button type="submit" size="sm" variant="danger">
                Offboard Vendor
              </Button>
            </form>
          )}
        </div>
      )}
    </Card>
  )
}
