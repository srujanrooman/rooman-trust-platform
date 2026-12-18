import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { apiFetch, ApiError, postJson } from '../../services/api'
import { useAuth } from '../../services/auth'
import {
  Alert,
  Badge,
  Button,
  Card,
  IconContracts,
  Input,
  PageHeader,
  Pagination,
  Select,
  StatCard,
  Table,
  TableContainer,
  Td,
  Th,
  type BadgeTone,
} from '../../shared/theme'
import type { ContractDashboard, ContractSummary, ContractTemplate, EligibleVendor } from './types'
import {
  AiDraftAssistantPanel,
  ContractsAnalyticsPanel,
  ContractsCalendarPanel,
  ContractsNotificationsPanel,
} from './ContractsEnterprisePanels'

export { ContractDetailPage } from './ContractDetailPage'
export { ContractTemplatesPage } from './ContractTemplatesPage'
export { ExternalSharePage } from './ExternalSharePage'

const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

function contractStatusTone(status: string): BadgeTone {
  if (['approved', 'executed'].includes(status)) return 'success'
  if (['terminated', 'voided', 'declined', 'expired'].includes(status)) return 'danger'
  if (['in_review', 'changes_requested', 'pending_approval', 'renewing'].includes(status)) {
    return 'warning'
  }
  if (['out_for_signature', 'partially_signed'].includes(status)) return 'info'
  return 'neutral'
}

const PAGE_SIZE = 25

export function ContractsPage() {
  const { can, state } = useAuth()
  const qc = useQueryClient()
  const isVendorSide =
    state.status === 'authenticated' && state.me.roles.includes('external_vendor')

  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [offset, setOffset] = useState(0)
  const [tab, setTab] = useState<'repository' | 'analytics' | 'calendar' | 'notifications'>(
    'repository',
  )

  const contracts = useQuery({
    queryKey: ['contracts', search, statusFilter, offset],
    queryFn: () => {
      const qs = new URLSearchParams()
      if (search.trim()) qs.set('q', search.trim())
      if (statusFilter) qs.set('status', statusFilter)
      qs.set('limit', String(PAGE_SIZE))
      qs.set('offset', String(offset))
      return apiFetch<{ items: ContractSummary[]; total?: number }>(
        `/api/v1/contracts?${qs.toString()}`,
      )
    },
    placeholderData: keepPreviousData,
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

  if (!can('contract.read'))
    return <Alert tone="danger">You do not have access to contracts.</Alert>

  const vendorNames = new Map((vendors.data?.items ?? []).map((v) => [v.id, v.legal_name]))
  const eligibleItems = eligible.data?.items ?? []

  const submit = (e: FormEvent) => {
    e.preventDefault()
    create.mutate()
  }

  return (
    <section className="mx-auto max-w-7xl space-y-6">
      <PageHeader
        eyebrow="Rooman Trust · Contract Lifecycle"
        title="Contracts"
        description="Track contract drafts, approvals, signatures, and obligations."
        actions={
          !isVendorSide ? (
            <Link
              className="inline-flex items-center rounded-[var(--radius-control)] border border-[var(--color-border-strong)] bg-[var(--color-surface-elevated)] px-3.5 py-2 text-sm font-medium text-[var(--color-ink)] transition-colors hover:bg-[var(--color-surface-subtle)]"
              to="/contracts/templates"
            >
              Templates &amp; Clause Library
            </Link>
          ) : undefined
        }
      />

      {!isVendorSide && (
        <div className="flex flex-wrap gap-2" role="tablist" aria-label="Contracts views">
          {(
            [
              ['repository', 'Repository'],
              ['analytics', 'Analytics & Reports'],
              ['calendar', 'Calendar'],
              ['notifications', 'Notifications'],
            ] as const
          ).map(([key, label]) => (
            <Button
              key={key}
              size="sm"
              variant={tab === key ? 'primary' : 'secondary'}
              role="tab"
              aria-selected={tab === key}
              onClick={() => setTab(key)}
            >
              {label}
            </Button>
          ))}
        </div>
      )}

      {tab === 'analytics' && !isVendorSide ? <ContractsAnalyticsPanel /> : null}
      {tab === 'calendar' && !isVendorSide ? <ContractsCalendarPanel /> : null}
      {tab === 'notifications' && !isVendorSide ? <ContractsNotificationsPanel /> : null}

      {tab === 'repository' && dash.data ? (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4" aria-live="polite">
          <StatCard
            label="Awaiting approval"
            value={dash.data.awaiting_approval}
            hint="Pending internal sign-off"
            accent="warning"
            icon={<IconContracts className="h-5 w-5" />}
          />
          <StatCard
            label="Out for signature"
            value={dash.data.out_for_signature}
            hint="Awaiting counterparty"
            accent="blue"
          />
          <StatCard
            label="Expiring in 30d"
            value={dash.data.expiring_within_30_days}
            hint={
              dash.data.flagged_vendor_contracts > 0
                ? `${dash.data.flagged_vendor_contracts} flagged vendor`
                : 'Renewal window'
            }
            accent="danger"
          />
          <StatCard
            label="Open obligations"
            value={dash.data.open_obligations}
            hint="Tracked deliverables"
            accent="brand"
          />
        </div>
      ) : null}

      {tab === 'repository' && (contracts.error ?? create.error) ? (
        <Alert tone="danger">{errText(contracts.error ?? create.error)}</Alert>
      ) : null}

      {tab === 'repository' && can('contract.create') ? (
        <Card className="max-w-4xl">
          <form onSubmit={submit} className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <h2 className="text-base font-semibold text-[var(--color-ink)] sm:col-span-2">
              Create contract
            </h2>
            <Select
              label="Active vendor"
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
            </Select>
            <Input
              label="Contract title"
              required
              value={form.title}
              onChange={(e) => setForm((f) => ({ ...f, title: e.target.value }))}
            />
            <Select
              label="Contract type"
              value={form.contract_type}
              onChange={(e) => setForm((f) => ({ ...f, contract_type: e.target.value }))}
            >
              <option value="supplier_agreement">Supplier Agreement</option>
              <option value="msa">MSA</option>
              <option value="nda">NDA</option>
              <option value="sow">SOW</option>
              <option value="dpa">DPA</option>
              <option value="other">Other</option>
            </Select>
            <Select
              label="Approved template (optional)"
              value={form.template_id}
              onChange={(e) => setForm((f) => ({ ...f, template_id: e.target.value }))}
            >
              <option value="">Custom body text</option>
              {(templates.data?.items ?? []).map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </Select>
            <Input
              label="Value amount"
              type="number"
              min="0"
              step="0.01"
              value={form.value_amount}
              onChange={(e) => setForm((f) => ({ ...f, value_amount: e.target.value }))}
            />
            <Input
              label="Signatory name"
              value={form.signer_name}
              onChange={(e) => setForm((f) => ({ ...f, signer_name: e.target.value }))}
            />
            <Input
              label="Signatory email"
              type="email"
              value={form.signer_email}
              onChange={(e) => setForm((f) => ({ ...f, signer_email: e.target.value }))}
            />
            <label className="space-y-1.5 text-sm sm:col-span-2">
              <span className="block font-medium text-[var(--color-ink)]">
                Agreement text (optional if template selected)
              </span>
              <textarea
                rows={3}
                className="w-full rounded-[var(--radius-control)] border border-[var(--color-border-strong)] bg-[var(--color-surface-elevated)] px-3 py-2 text-sm text-[var(--color-ink)]"
                value={form.body_text}
                onChange={(e) => setForm((f) => ({ ...f, body_text: e.target.value }))}
              />
            </label>
            <div className="sm:col-span-2">
              <Button type="submit" disabled={create.isPending}>
                Create contract
              </Button>
            </div>
          </form>
        </Card>
      ) : null}

      {tab === 'repository' ? (
        <>
          <div className="flex flex-wrap gap-3 text-sm">
            <input
              aria-label="Search contracts"
              placeholder="Search by title…"
              className="rounded-[var(--radius-control)] border border-[var(--color-border-strong)] bg-[var(--color-surface-elevated)] px-3 py-2 text-sm text-[var(--color-ink)]"
              value={search}
              onChange={(e) => {
                setSearch(e.target.value)
                setOffset(0)
              }}
            />
            <select
              aria-label="Filter by status"
              className="rounded-[var(--radius-control)] border border-[var(--color-border-strong)] bg-[var(--color-surface-elevated)] px-3 py-2 text-sm text-[var(--color-ink)]"
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value)
                setOffset(0)
              }}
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

          <TableContainer>
            <Table>
              <thead>
                <tr>
                  <Th>Title</Th>
                  <Th>Type</Th>
                  <Th>Status</Th>
                  <Th>Version</Th>
                  <Th>Value</Th>
                </tr>
              </thead>
              <tbody>
                {(contracts.data?.items ?? []).map((c) => (
                  <tr key={c.id} className="hover:bg-[var(--color-surface)]">
                    <Td className="font-medium">
                      <Link
                        className="text-[var(--color-link)] underline"
                        to={`/contracts/${c.id}`}
                      >
                        {c.title}
                      </Link>
                    </Td>
                    <Td>{c.contract_type}</Td>
                    <Td>
                      <Badge tone={contractStatusTone(c.status)}>{c.status}</Badge>
                    </Td>
                    <Td className="tabular-nums">v{c.current_version_no}</Td>
                    <Td className="tabular-nums">
                      {c.value_amount ? `${c.value_currency ?? ''} ${c.value_amount}` : '—'}
                    </Td>
                  </tr>
                ))}
                {contracts.data?.items.length === 0 ? (
                  <tr>
                    <Td className="py-6 text-center text-[var(--color-ink-muted)]" colSpan={5}>
                      No contracts yet.
                    </Td>
                  </tr>
                ) : null}
              </tbody>
            </Table>
          </TableContainer>
          <Pagination
            offset={offset}
            limit={PAGE_SIZE}
            total={contracts.data?.total ?? 0}
            onChange={setOffset}
          />
          {can('contract.create') && !isVendorSide ? (
            <AiDraftAssistantPanel
              onUseDraft={(text) => setForm((f) => ({ ...f, body_text: text }))}
            />
          ) : null}
        </>
      ) : null}
    </section>
  )
}
