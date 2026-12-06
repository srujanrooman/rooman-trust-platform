import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { apiFetch, getMeta } from '../services/api'
import { useAuth } from '../services/auth'
import { listPrivacyRequests } from './privacy_compliance/api'
import { getAiUsage } from './trust_ai/api'
import {
  Alert,
  Badge,
  Card,
  DonutChart,
  HorizontalBarChart,
  IconAi,
  IconCompliance,
  IconContracts,
  IconForms,
  IconVault,
  IconVendors,
  ProgressGauge,
  StatCard,
} from '../shared/theme'

interface VendorSummary {
  id: string
  status: string
  risk_tier?: string | null
}

interface ContractSummary {
  id: string
  status: string
}

interface FormSummary {
  id: string
  status: string
}

interface VaultSummary {
  id: string
  status: string
}

interface AuditEventSummary {
  id: string
  action: string
  resource_kind: string
  outcome: string
  occurred_at: string
}

export function DashboardPage() {
  const { state, can } = useAuth()
  const meta = useQuery({ queryKey: ['meta'], queryFn: getMeta })

  const canVendors = can('vendor.read')
  const canContracts = can('contract.read')
  const canForms = can('form.read')
  const canVault = can('vault.item.read_meta')
  const canAi = can('ai.job.read')
  const canPrivacy = can('privacy.read')
  const canAudit = can('audit.read')

  const vendors = useQuery({
    queryKey: ['dashboard-vendors'],
    queryFn: () => apiFetch<{ items: VendorSummary[] }>('/api/v1/vendors?limit=100'),
    enabled: canVendors,
  })
  const contracts = useQuery({
    queryKey: ['dashboard-contracts'],
    queryFn: () => apiFetch<{ items: ContractSummary[] }>('/api/v1/contracts?limit=100'),
    enabled: canContracts,
  })
  const forms = useQuery({
    queryKey: ['dashboard-forms'],
    queryFn: () => apiFetch<{ items: FormSummary[] }>('/api/v1/forms?limit=100'),
    enabled: canForms,
  })
  const vault = useQuery({
    queryKey: ['dashboard-vault'],
    queryFn: () =>
      apiFetch<{ items: VaultSummary[]; total?: number }>('/api/v1/vault/items?limit=100'),
    enabled: canVault,
  })
  const aiOverview = useQuery({
    queryKey: ['dashboard-ai'],
    queryFn: getAiUsage,
    enabled: canAi,
  })
  const dsars = useQuery({
    queryKey: ['dashboard-dsars'],
    queryFn: () => listPrivacyRequests({ limit: 100 }),
    enabled: canPrivacy,
  })
  const audit = useQuery({
    queryKey: ['dashboard-audit'],
    queryFn: () => apiFetch<{ items: AuditEventSummary[] }>('/api/v1/audit-events?limit=6'),
    enabled: canAudit,
  })

  const vendorItems = vendors.data?.items ?? []
  const activeVendors = vendorItems.filter((v) => v.status === 'active').length
  const contractItems = contracts.data?.items ?? []
  const activeContracts = contractItems.filter((c) => c.status === 'active').length
  const formItems = forms.data?.items ?? []
  const publishedForms = formItems.filter((f) => f.status === 'published').length
  const vaultItems = vault.data?.items ?? []
  const activeVault = vaultItems.filter((v) => v.status === 'active').length
  const dsarItems = dsars.data?.items ?? []
  const openDsars = dsarItems.filter(
    (d) => !['fulfilled', 'rejected', 'closed'].includes(d.status),
  ).length
  const auditItems = audit.data?.items ?? []

  const userName = state.status === 'authenticated' ? state.me.user.display_name : 'User'

  const aiJobsPct =
    aiOverview.data && aiOverview.data.jobs_limit > 0
      ? Math.round((aiOverview.data.jobs_reserved / aiOverview.data.jobs_limit) * 100)
      : undefined

  return (
    <section className="mx-auto max-w-7xl space-y-6">
      {/* Executive Rooman Trust Banner */}
      <div className="relative overflow-hidden rounded-[var(--radius-card)] bg-[#1A1C1E] p-6 text-white shadow-[var(--shadow-card-hover)] md:p-7">
        <div
          className="pointer-events-none absolute -top-20 -right-16 h-64 w-64 rounded-full bg-[#508CCC]/25 blur-3xl"
          aria-hidden="true"
        />
        <div
          className="pointer-events-none absolute -bottom-20 left-1/3 h-48 w-48 rounded-full bg-[#6D73C2]/20 blur-3xl"
          aria-hidden="true"
        />
        <div className="relative z-10 flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1.5">
            <p className="text-xs font-semibold tracking-wide text-[#F9D460]">
              Rooman Trust · Staff. Train. Build. Transform.
            </p>
            <h1 className="text-2xl font-bold tracking-tight text-white md:text-3xl">
              Workspace Governance Overview
            </h1>
            <p className="text-sm text-white/80">
              Welcome back, <span className="font-medium text-white">{userName}</span>. Live
              tenant-isolated governance overview across vendors, contracts, compliance, and Trust
              AI.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {meta.data ? (
              <span className="inline-flex items-center gap-1.5 rounded-[var(--radius-pill)] border border-[#4EBF5B]/40 bg-[#2D7A3E]/40 px-3.5 py-1 text-xs font-medium text-white">
                <span className="h-2 w-2 rounded-full bg-[#4EBF5B]" aria-hidden="true" />
                {meta.data.service} v{meta.data.version} ({meta.data.environment})
              </span>
            ) : meta.isError ? (
              <Badge tone="danger">API Unreachable</Badge>
            ) : (
              <Badge tone="neutral">Connecting…</Badge>
            )}
          </div>
        </div>
      </div>

      {meta.isError ? <Alert tone="danger">API unreachable. Is the backend running?</Alert> : null}

      {/* KPI Summary Strip (100% live API data) */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
        <StatCard
          label="Vendors"
          value={canVendors ? (vendors.isPending ? '…' : vendorItems.length) : '—'}
          hint={canVendors ? `${activeVendors} active` : 'No access'}
          accent="blue"
          icon={<IconVendors className="h-5 w-5" />}
        />
        <StatCard
          label="Contracts"
          value={canContracts ? (contracts.isPending ? '…' : contractItems.length) : '—'}
          hint={canContracts ? `${activeContracts} active` : 'No access'}
          accent="brand"
          icon={<IconContracts className="h-5 w-5" />}
        />
        <StatCard
          label="Forms"
          value={canForms ? (forms.isPending ? '…' : formItems.length) : '—'}
          hint={canForms ? `${publishedForms} published` : 'No access'}
          accent="success"
          icon={<IconForms className="h-5 w-5" />}
        />
        <StatCard
          label="Vault Secrets"
          value={canVault ? (vault.isPending ? '…' : vaultItems.length) : '—'}
          hint={canVault ? `${activeVault} active` : 'No access'}
          accent="gold"
          icon={<IconVault className="h-5 w-5" />}
        />
        <StatCard
          label="Trust AI Jobs"
          value={canAi ? (aiOverview.isPending ? '…' : (aiOverview.data?.jobs_reserved ?? 0)) : '—'}
          hint={
            canAi && aiOverview.data ? `of ${aiOverview.data.jobs_limit} monthly` : 'Advisory AI'
          }
          accent="blue"
          progress={aiJobsPct}
          icon={<IconAi className="h-5 w-5" />}
        />
        <StatCard
          label="Privacy DSARs"
          value={canPrivacy ? (dsars.isPending ? '…' : dsarItems.length) : '—'}
          hint={canPrivacy ? `${openDsars} open` : 'No access'}
          accent="warning"
          icon={<IconCompliance className="h-5 w-5" />}
        />
      </div>

      {/* Live Governance Visualizations */}
      <div className="grid gap-5 lg:grid-cols-3">
        <Card className="p-6">
          <div className="mb-4 flex items-center justify-between">
            <div>
              <h2 className="text-base font-semibold text-[var(--color-ink)]">
                Vendor &amp; Contract Mix
              </h2>
              <p className="text-xs text-[var(--color-ink-muted)]">
                Live portfolio breakdown by lifecycle state
              </p>
            </div>
            <Link
              to="/vendors"
              className="text-xs font-semibold text-[#1A1C1E] underline hover:text-[#2D7A3E]"
            >
              View all
            </Link>
          </div>
          <DonutChart
            centerValue={vendorItems.length + contractItems.length}
            centerLabel="Records"
            emptyLabel="No vendor or contract records yet."
            segments={[
              { label: 'Active Vendors', value: activeVendors, color: '#2D7A3E' },
              {
                label: 'Other Vendors',
                value: Math.max(0, vendorItems.length - activeVendors),
                color: '#508CCC',
              },
              { label: 'Active Contracts', value: activeContracts, color: '#1A1C1E' },
              {
                label: 'Draft / In-Progress Contracts',
                value: Math.max(0, contractItems.length - activeContracts),
                color: '#F79E33',
              },
            ]}
          />
        </Card>

        <Card className="p-6">
          <div className="mb-4 flex items-center justify-between">
            <div>
              <h2 className="text-base font-semibold text-[var(--color-ink)]">
                Trust AI Quota &amp; Controls
              </h2>
              <p className="text-xs text-[var(--color-ink-muted)]">
                {aiOverview.data
                  ? `Period ${aiOverview.data.period_key}`
                  : 'Human-reviewed AI signals'}
              </p>
            </div>
            <Link
              to="/ai-review"
              className="text-xs font-semibold text-[#1A1C1E] underline hover:text-[#2D7A3E]"
            >
              View quota
            </Link>
          </div>
          {canAi && aiOverview.data ? (
            <div className="space-y-4">
              <ProgressGauge
                label="Monthly AI Jobs Reserved"
                used={aiOverview.data.jobs_reserved}
                limit={aiOverview.data.jobs_limit}
                color="#508CCC"
              />
              <ProgressGauge
                label="Estimated Token Budget"
                used={aiOverview.data.tokens_reserved}
                limit={aiOverview.data.tokens_limit}
                color="#6D73C2"
              />
              <p className="rounded-lg bg-[var(--color-warning-bg)] px-3 py-2 text-xs text-[var(--color-warning-fg)]">
                Advisory-only: AI outputs require human review before applying changes.
              </p>
            </div>
          ) : (
            <p className="text-sm text-[var(--color-ink-muted)]">
              {canAi ? 'Loading Trust AI quota…' : 'Trust AI overview requires AI read access.'}
            </p>
          )}
        </Card>

        <Card className="p-6">
          <div className="mb-4 flex items-center justify-between">
            <div>
              <h2 className="text-base font-semibold text-[var(--color-ink)]">
                Security &amp; Compliance Posture
              </h2>
              <p className="text-xs text-[var(--color-ink-muted)]">
                Active records across Vault, Forms, and DPDP
              </p>
            </div>
            <Link
              to="/compliance"
              className="text-xs font-semibold text-[#1A1C1E] underline hover:text-[#2D7A3E]"
            >
              View posture
            </Link>
          </div>
          <HorizontalBarChart
            emptyLabel="No security or compliance records loaded."
            items={[
              { label: 'Active Vault Secrets', value: activeVault, color: '#1A1C1E' },
              { label: 'Published Forms', value: publishedForms, color: '#2D7A3E' },
              { label: 'Privacy DSAR Requests', value: dsarItems.length, color: '#508CCC' },
              { label: 'Open DSARs', value: openDsars, color: '#F79E33' },
            ]}
          />
        </Card>
      </div>

      {/* Recent Audit Activity */}
      <Card className="p-6">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold text-[var(--color-ink)]">
              Recent Tenant Activity
            </h2>
            <p className="text-xs text-[var(--color-ink-muted)]">
              Immutable audit trail for this workspace
            </p>
          </div>
          <Link to="/audit" className="text-xs font-semibold text-[#2563eb] hover:underline">
            Full audit log
          </Link>
        </div>
        {!canAudit ? (
          <p className="text-sm text-[var(--color-ink-muted)]">
            Audit trail requires audit read permission.
          </p>
        ) : audit.isPending ? (
          <p className="text-sm text-[var(--color-ink-muted)]">Loading recent events…</p>
        ) : auditItems.length === 0 ? (
          <p className="text-sm text-[var(--color-ink-muted)]">No audit events recorded yet.</p>
        ) : (
          <div className="divide-y divide-[var(--color-border)]">
            {auditItems.map((ev) => (
              <div
                key={ev.id}
                className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-sm"
              >
                <div className="flex items-center gap-2.5">
                  <Badge tone={ev.outcome === 'success' ? 'success' : 'warning'}>
                    {ev.outcome}
                  </Badge>
                  <span className="font-medium text-[var(--color-ink)]">{ev.action}</span>
                  <span className="text-xs text-[var(--color-ink-muted)]">{ev.resource_kind}</span>
                </div>
                <span className="tabular-nums text-xs text-[var(--color-ink-muted)]">
                  {new Date(ev.occurred_at).toLocaleString()}
                </span>
              </div>
            ))}
          </div>
        )}
      </Card>
    </section>
  )
}

export function ModulePlaceholder({ title }: { title: string }) {
  return (
    <section className="mx-auto max-w-5xl space-y-4">
      <h1 className="text-2xl font-semibold text-[var(--color-ink)]">{title}</h1>
      <Card>
        <p className="text-sm text-[var(--color-ink-muted)]">
          This module is not yet configured for this workspace.
        </p>
      </Card>
    </section>
  )
}

export function NotFoundPage() {
  return (
    <section className="mx-auto max-w-lg py-12">
      <Card className="space-y-3 text-center">
        <Badge tone="neutral">404</Badge>
        <h1 className="text-2xl font-semibold text-[var(--color-ink)]">Page not found</h1>
        <p className="text-sm text-[var(--color-ink-muted)]">
          The requested page does not exist or has moved.
        </p>
        <div>
          <Link className="text-sm font-medium text-[var(--color-link)] underline" to="/">
            Return to Dashboard
          </Link>
        </div>
      </Card>
    </section>
  )
}
