import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent, type ReactNode } from 'react'
import { Link, Navigate, useParams } from 'react-router-dom'
import { apiFetch, ApiError, API_BASE_URL, getAccessToken, postJson } from '../../services/api'
import { useAuth } from '../../services/auth'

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

function Err({ error }: { error: unknown }) {
  return error ? (
    <p role="alert" className="mb-3 text-sm text-red-700">
      {errText(error)}
    </p>
  ) : null
}

function Badge({ children }: { children: ReactNode }) {
  return <span className="rounded bg-slate-200 px-2 py-0.5 text-xs">{children}</span>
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
  if (!can('vendor.read')) return <p role="alert">You do not have access to vendors.</p>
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
  return (
    <section>
      <h1 className="mb-4 text-2xl font-semibold">Vendors</h1>
      {dash.data && (
        <p className="mb-4 text-sm" aria-live="polite">
          Awaiting review: <strong>{dash.data.awaiting_review}</strong> ·{' '}
          {Object.entries(dash.data.by_status)
            .map(([k, v]) => `${k}: ${v}`)
            .join(' · ') || 'no vendors yet'}
        </p>
      )}
      <Err error={vendors.error ?? create.error} />
      {can('vendor.manage') && (
        <form
          onSubmit={submit}
          className="mb-6 grid max-w-2xl grid-cols-2 gap-3 rounded border bg-white p-4"
        >
          <h2 className="col-span-2 font-medium">Add a vendor</h2>
          {(
            [
              ['legal_name', 'Legal name', true],
              ['contact_name', 'Contact name', true],
              ['contact_email', 'Contact email', true],
              ['country', 'Country (2-letter code)', false],
              ['category', 'Category', false],
            ] as const
          ).map(([k, label, req]) => (
            <label key={k} className="text-sm">
              <span className="mb-1 block">{label}</span>
              <input
                className="w-full rounded border px-2 py-1"
                value={form[k]}
                required={req}
                type={k === 'contact_email' ? 'email' : 'text'}
                maxLength={k === 'country' ? 2 : undefined}
                onChange={set(k)}
              />
            </label>
          ))}
          <button type="submit" className="col-span-2 rounded bg-brand px-4 py-2 text-white">
            Create vendor
          </button>
        </form>
      )}
      <table className="w-full bg-white text-left text-sm">
        <caption className="mb-2 text-left font-medium">Vendor list</caption>
        <thead>
          <tr>
            <th className="p-2">Name</th>
            <th className="p-2">Status</th>
            <th className="p-2">Contact</th>
          </tr>
        </thead>
        <tbody>
          {items.map((v) => (
            <tr key={v.id} className="border-t">
              <td className="p-2">
                <Link className="underline" to={`/vendors/${v.id}`}>
                  {v.legal_name}
                </Link>
              </td>
              <td className="p-2">
                <Badge>{v.status}</Badge>
              </td>
              <td className="p-2">{v.contact?.email}</td>
            </tr>
          ))}
        </tbody>
      </table>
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
  if (vendor.isError) return <p role="alert">{errText(vendor.error)}</p>
  if (!v) return <p>Loading…</p>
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
    <section>
      <h1 className="mb-1 text-2xl font-semibold">{v.legal_name}</h1>
      <p className="mb-4 text-sm">
        Status: <Badge>{v.status}</Badge>
        {v.risk_tier && (
          <>
            {' '}
            Risk tier: <Badge>{v.risk_tier}</Badge>
          </>
        )}
        {v.tax_id_last4 && <> · Tax ID ending {v.tax_id_last4}</>}
      </p>
      {v.status_reason && (
        <p className="mb-3 rounded border border-amber-300 bg-amber-50 p-2 text-sm">
          Reviewer note: {v.status_reason}
        </p>
      )}
      <Err error={err} />

      {gaps.data &&
        (gaps.data.missing_documents.length > 0 || gaps.data.missing_profile_fields.length > 0) && (
          <div
            className="mb-4 rounded border bg-white p-3 text-sm"
            aria-label="Missing information"
          >
            <h2 className="font-medium">Still missing</h2>
            <ul className="list-disc pl-5">
              {gaps.data.missing_profile_fields.map((f) => (
                <li key={f}>Profile: {f.replace('_', ' ')}</li>
              ))}
              {gaps.data.missing_documents.map((f) => (
                <li key={f}>Document: {f.replace(/_/g, ' ')}</li>
              ))}
            </ul>
          </div>
        )}

      {can('vendor.manage') && v.status === 'draft' && (
        <button
          type="button"
          className="mb-4 rounded bg-brand px-4 py-2 text-white"
          onClick={() => invite.mutate()}
        >
          Send invitation to {v.contact?.email}
        </button>
      )}
      {can('vendor.manage') && v.status === 'invited' && (
        <button type="button" className="mb-4 underline" onClick={() => invite.mutate()}>
          Resend invitation
        </button>
      )}

      {editable && (
        <form
          className="mb-6 flex items-end gap-3 rounded border bg-white p-3"
          onSubmit={(e) => {
            e.preventDefault()
            save.mutate()
          }}
        >
          <label className="text-sm">
            <span className="mb-1 block">Tax identifier</span>
            <input
              className="rounded border px-2 py-1"
              value={taxId}
              onChange={(e) => setTaxId(e.target.value)}
              required
            />
          </label>
          <button type="submit" className="rounded border px-3 py-1">
            Save
          </button>
        </form>
      )}

      <h2 className="mb-2 font-medium">Checklist</h2>
      <table className="mb-6 w-full bg-white text-left text-sm">
        <tbody>
          {v.checklist?.map((i) => (
            <tr key={i.requirement_key} className="border-t">
              <td className="p-2">
                {i.label} {i.mandatory && <Badge>required</Badge>}
              </td>
              <td className="p-2">
                <Badge>{i.status}</Badge>
              </td>
              <td className="p-2">{i.expires_on ? `expires ${i.expires_on}` : ''}</td>
              <td className="p-2">
                {can('vendor.verify') && i.status === 'submitted' && (
                  <button
                    type="button"
                    className="underline"
                    onClick={() => verify.mutate({ key: i.requirement_key, status: 'verified' })}
                  >
                    Verify {i.label}
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {editable && can('vendor.document.upload') && (
        <div className="mb-4 flex items-end gap-3 rounded border bg-white p-3">
          <label className="text-sm">
            <span className="mb-1 block">Document type</span>
            <select
              className="rounded border px-2 py-1"
              value={docType}
              onChange={(e) => setDocType(e.target.value)}
            >
              {v.checklist?.map((i) => (
                <option key={i.requirement_key} value={i.requirement_key}>
                  {i.label}
                </option>
              ))}
            </select>
          </label>
          <label className="text-sm">
            <span className="mb-1 block">File (PDF, PNG, JPEG or text, max 10 MB)</span>
            <input
              type="file"
              accept=".pdf,.png,.jpg,.jpeg,.txt"
              onChange={(e) => {
                const f = e.target.files?.[0]
                if (f) upload.mutate(f)
                e.target.value = ''
              }}
            />
          </label>
        </div>
      )}
      <table className="mb-6 w-full bg-white text-left text-sm">
        <caption className="mb-2 text-left font-medium">Documents</caption>
        <tbody>
          {docs.data?.items.map((d) => (
            <tr key={d.id} className="border-t">
              <td className="p-2">{d.filename}</td>
              <td className="p-2">{d.doc_type.replace(/_/g, ' ')}</td>
              <td className="p-2">
                <Badge>{d.status}</Badge>
              </td>
              <td className="p-2 text-xs">
                {d.status === 'rejected' ? d.scan_result : d.analysis_status}
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {can('ai.job.read') && (
        <div className="mb-6">
          <h2 className="font-medium">Document analysis (advisory)</h2>
          <p className="mb-2 text-xs text-slate-600">
            Suggestions come from deterministic rules, not a language model. Nothing is applied
            until you accept it.
          </p>
          <ul className="space-y-2">
            {sugg.data?.items.map((s) => (
              <li key={s.id} className="rounded border bg-white p-2 text-sm">
                <strong>{s.kind.replace(/_/g, ' ')}</strong>
                {s.value && <>: {s.value}</>} <Badge>{s.severity}</Badge> <Badge>{s.status}</Badge>
                {s.evidence && <div className="text-xs text-slate-600">“{s.evidence}”</div>}
                {s.status === 'pending' && can('ai.result.review') && (
                  <span className="ml-2 space-x-2">
                    <button
                      type="button"
                      className="underline"
                      onClick={() => review.mutate({ sid: s.id, decision: 'accept' })}
                    >
                      Accept
                    </button>
                    <button
                      type="button"
                      className="underline"
                      onClick={() => review.mutate({ sid: s.id, decision: 'reject' })}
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

      {can('vendor.verify') && (
        <div className="mb-6 rounded border bg-white p-3 text-sm">
          <button type="button" className="underline" onClick={() => assess.mutate()}>
            Run risk assessment
          </button>
          {risk && (
            <div aria-live="polite">
              <p>
                Suggested tier: <strong>{risk.tier}</strong> (score {risk.score}, advisory — you
                decide the final tier)
              </p>
              <ul className="list-disc pl-5">
                {risk.factors.map((f) => (
                  <li key={f.factor}>
                    {f.factor.replace(/_/g, ' ')} (+{f.points}): {f.detail}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}

      {isVendorSide && ['onboarding', 'changes_requested'].includes(v.status) && (
        <button
          type="button"
          className="rounded bg-brand px-4 py-2 text-white"
          onClick={() => action.mutate('submit')}
        >
          Submit for review
        </button>
      )}
      {!isVendorSide && (
        <div className="rounded border bg-white p-3">
          <label className="mr-3 text-sm">
            Reason / note{' '}
            <input
              className="rounded border px-2 py-1"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
          <label className="mr-3 text-sm">
            Final risk tier{' '}
            <select
              className="rounded border px-2 py-1"
              value={riskTier}
              onChange={(e) => setRiskTier(e.target.value)}
            >
              <option>low</option>
              <option>medium</option>
              <option>high</option>
            </select>
          </label>
          <div className="mt-3 flex flex-wrap gap-2">
            {internalActions
              .filter(([, , perm]) => can(perm))
              .map(([a, label]) => (
                <button
                  key={a}
                  type="button"
                  className="rounded border px-3 py-1"
                  onClick={() => action.mutate(a)}
                >
                  {label}
                </button>
              ))}
          </div>
        </div>
      )}
    </section>
  )
}
