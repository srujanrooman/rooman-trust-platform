import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { apiFetch, ApiError, postJson } from '../../services/api'
import { useAuth } from '../../services/auth'
import type {
  ContractDashboard,
  ContractSummary,
  ContractTemplate,
  EligibleVendor,
} from './types'

export { ContractDetailPage } from './ContractDetailPage'
export { ContractTemplatesPage } from './ContractTemplatesPage'

const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

export function ContractsPage() {
  const { can, state } = useAuth()
  const qc = useQueryClient()
  const isVendorSide =
    state.status === 'authenticated' &&
    (state.me.roles.includes('external_vendor') || can('vendor.submit'))

  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('')

  const contracts = useQuery({
    queryKey: ['contracts', search, statusFilter],
    queryFn: () => {
      const qs = new URLSearchParams()
      if (search.trim()) qs.set('q', search.trim())
      if (statusFilter) qs.set('status', statusFilter)
      const qstr = qs.toString()
      return apiFetch<{ items: ContractSummary[] }>(`/api/v1/contracts${qstr ? `?${qstr}` : ''}`)
    },
    enabled: can('contract.read'),
  })

  const dash = useQuery({
    queryKey: ['contracts-dashboard'],
    queryFn: () => apiFetch<ContractDashboard>('/api/v1/contracts/dashboard'),
    enabled: can('contract.read') && !isVendorSide,
  })

  const eligible = useQuery({
    queryKey: ['eligible-vendors'],
    queryFn: () => apiFetch<{ items: EligibleVendor[] }>('/api/v1/contracts/eligible-vendors'),
    enabled: can('contract.create'),
  })

  const templates = useQuery({
    queryKey: ['contract-templates-approved'],
    queryFn: () =>
      apiFetch<{ items: ContractTemplate[] }>('/api/v1/contract-templates?status=approved'),
    enabled: can('contract.create'),
  })

  const vendors = useQuery({
    queryKey: ['vendors'],
    queryFn: () => apiFetch<{ items: { id: string; legal_name: string }[] }>('/api/v1/vendors'),
    enabled: can('vendor.read') && can('contract.create'),
  })

  const [form, setForm] = useState({
    vendor_id: '',
    title: '',
    contract_type: 'supplier_agreement',
    template_id: '',
    value_amount: '',
    value_currency: 'INR',
    signer_name: '',
    signer_email: '',
    body_text: '',
  })

  const create = useMutation({
    mutationFn: () =>
      postJson<ContractSummary>('/api/v1/contracts', {
        vendor_id: form.vendor_id,
        title: form.title,
        contract_type: form.contract_type,
        template_id: form.template_id || undefined,
        value_amount: form.value_amount || undefined,
        value_currency: form.value_amount ? form.value_currency : undefined,
        body_text: form.body_text || undefined,
        parties:
          form.signer_name && form.signer_email
            ? [
                {
                  party_kind: 'vendor',
                  name: form.signer_name,
                  email: form.signer_email,
                  role_label: 'Authorized Signatory',
                },
              ]
            : [],
      }),
    onSuccess: () => {
      setForm((f) => ({ ...f, title: '', value_amount: '', body_text: '' }))
      void qc.invalidateQueries({ queryKey: ['contracts'] })
      void qc.invalidateQueries({ queryKey: ['contracts-dashboard'] })
    },
  })

  if (!can('contract.read')) return <p role="alert">You do not have access to contracts.</p>

  const vendorNames = new Map((vendors.data?.items ?? []).map((v) => [v.id, v.legal_name]))
  const eligibleItems = eligible.data?.items ?? []

  const submit = (e: FormEvent) => {
    e.preventDefault()
    create.mutate()
  }

  return (
    <section>
      <div className="mb-4 flex items-center justify-between">
        <h1 className="text-2xl font-semibold">Contracts</h1>
        {!isVendorSide && (
          <Link className="text-sm underline" to="/contracts/templates">
            Templates &amp; Clause Library
          </Link>
        )}
      </div>

      {dash.data && (
        <p className="mb-4 text-sm" aria-live="polite">
          Awaiting approval: <strong>{dash.data.awaiting_approval}</strong> · Out for signature:{' '}
          <strong>{dash.data.out_for_signature}</strong> · Expiring in 30d:{' '}
          <strong>{dash.data.expiring_within_30_days}</strong> · Open obligations:{' '}
          <strong>{dash.data.open_obligations}</strong>
          {dash.data.flagged_vendor_contracts > 0 && (
            <>
              {' '}
              · Flagged vendor: <strong>{dash.data.flagged_vendor_contracts}</strong>
            </>
          )}
        </p>
      )}

      {(contracts.error ?? create.error) && (
        <p role="alert" className="mb-3 text-sm text-red-700">
          {errText(contracts.error ?? create.error)}
        </p>
      )}

      {can('contract.create') && (
        <form
          onSubmit={submit}
          className="mb-6 grid max-w-3xl grid-cols-2 gap-3 rounded border bg-white p-4 text-sm"
        >
          <h2 className="col-span-2 font-medium">Create contract</h2>
          <label>
            <span className="mb-1 block">Active vendor</span>
            <select
              className="w-full rounded border px-2 py-1"
              required
              value={form.vendor_id}
              onChange={(e) => setForm((f) => ({ ...f, vendor_id: e.target.value }))}
            >
              <option value="">Select active vendor…</option>
              {eligibleItems.map((ev) => (
                <option key={ev.vendor_id} value={ev.vendor_id}>
                  {vendorNames.get(ev.vendor_id) ?? ev.vendor_id}
                </option>
              ))}
            </select>
          </label>
          <label>
            <span className="mb-1 block">Contract title</span>
            <input
              className="w-full rounded border px-2 py-1"
              required
              value={form.title}
              onChange={(e) => setForm((f) => ({ ...f, title: e.target.value }))}
            />
          </label>
          <label>
            <span className="mb-1 block">Contract type</span>
            <select
              className="w-full rounded border px-2 py-1"
              value={form.contract_type}
              onChange={(e) => setForm((f) => ({ ...f, contract_type: e.target.value }))}
            >
              <option value="supplier_agreement">Supplier Agreement</option>
              <option value="msa">MSA</option>
              <option value="nda">NDA</option>
              <option value="sow">SOW</option>
              <option value="dpa">DPA</option>
              <option value="other">Other</option>
            </select>
          </label>
          <label>
            <span className="mb-1 block">Approved template (optional)</span>
            <select
              className="w-full rounded border px-2 py-1"
              value={form.template_id}
              onChange={(e) => setForm((f) => ({ ...f, template_id: e.target.value }))}
            >
              <option value="">Custom body text</option>
              {(templates.data?.items ?? []).map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            <span className="mb-1 block">Value amount</span>
            <input
              type="number"
              min="0"
              step="0.01"
              className="w-full rounded border px-2 py-1"
              value={form.value_amount}
              onChange={(e) => setForm((f) => ({ ...f, value_amount: e.target.value }))}
            />
          </label>
          <label>
            <span className="mb-1 block">Signatory name</span>
            <input
              className="w-full rounded border px-2 py-1"
              value={form.signer_name}
              onChange={(e) => setForm((f) => ({ ...f, signer_name: e.target.value }))}
            />
          </label>
          <label>
            <span className="mb-1 block">Signatory email</span>
            <input
              type="email"
              className="w-full rounded border px-2 py-1"
              value={form.signer_email}
              onChange={(e) => setForm((f) => ({ ...f, signer_email: e.target.value }))}
            />
          </label>
          <label className="col-span-2">
            <span className="mb-1 block">Agreement text (optional if template selected)</span>
            <textarea
              rows={3}
              className="w-full rounded border px-2 py-1"
              value={form.body_text}
              onChange={(e) => setForm((f) => ({ ...f, body_text: e.target.value }))}
            />
          </label>
          <div className="col-span-2">
            <button
              type="submit"
              disabled={create.isPending}
              className="rounded bg-brand px-4 py-2 text-white"
            >
              Create contract
            </button>
          </div>
        </form>
      )}

      <div className="mb-3 flex flex-wrap gap-2 text-sm">
        <input
          aria-label="Search contracts"
          placeholder="Search by title…"
          className="rounded border px-2 py-1"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <select
          aria-label="Filter by status"
          className="rounded border px-2 py-1"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
        >
          <option value="">All statuses</option>
          {[
            'draft',
            'in_review',
            'changes_requested',
            'pending_approval',
            'approved',
            'out_for_signature',
            'partially_signed',
            'executed',
            'declined',
            'renewing',
            'terminated',
            'expired',
            'voided',
            'archived',
          ].map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </select>
      </div>

      <table className="w-full bg-white text-left text-sm">
        <thead>
          <tr>
            <th className="p-2">Title</th>
            <th className="p-2">Type</th>
            <th className="p-2">Status</th>
            <th className="p-2">Version</th>
            <th className="p-2">Value</th>
          </tr>
        </thead>
        <tbody>
          {(contracts.data?.items ?? []).map((c) => (
            <tr key={c.id} className="border-t">
              <td className="p-2 font-medium">
                <Link className="underline" to={`/contracts/${c.id}`}>
                  {c.title}
                </Link>
              </td>
              <td className="p-2">{c.contract_type}</td>
              <td className="p-2">{c.status}</td>
              <td className="p-2">v{c.current_version_no}</td>
              <td className="p-2">
                {c.value_amount ? `${c.value_currency ?? ''} ${c.value_amount}` : '—'}
              </td>
            </tr>
          ))}
          {contracts.data?.items.length === 0 && (
            <tr>
              <td className="p-4 text-slate-500" colSpan={5}>
                No contracts yet.
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </section>
  )
}
