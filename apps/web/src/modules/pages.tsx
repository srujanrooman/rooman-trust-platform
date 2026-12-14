import { useQuery } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { apiFetch, ApiError, getMeta } from '../services/api'
import { useAuth } from '../services/auth'
import { getAiUsage } from './trust_ai/api'
import { LazyGovernanceScene, RevealSection, StaggerGrid } from '../shared/motion'
import {
  Alert,
  Badge,
  Button,
  Card,
  DonutChart,
  HorizontalBarChart,
  IconAi,
  IconCompliance,
  IconContracts,
  IconForms,
  IconVault,
  IconVendors,
  Input,
  ProgressGauge,
  Select,
  StatCard,
} from '../shared/theme'

interface WorkspaceDashboard {
  contracts: {
    total: number
    active: number
    pending_approvals: number
    expiring_soon: number
    overdue_obligations: number
    recent: { id: string; title: string; status: string; end_on: string | null }[]
  } | null
  forms: {
    total: number
    published: number
    submissions_total: number
    pending_approvals: number
  } | null
  vault: {
    total_active: number
    expiring_soon: number
    rotation_failures: number
    security_alerts: number
  } | null
  vendors: {
    total: number
    active: number
    pending_reviews: number
    risk_distribution: Record<string, number>
  } | null
  documents: {
    total: number
    extracted_count: number
    recent: {
      id: string
      filename: string
      source: string
      status: string
      url: string
      created_at: string
    }[]
  } | null
  privacy: {
    open_dsars: number
    unresolved_findings: number
    upcoming_deadlines: number
  } | null
  integrations: {
    active_api_keys: number
    webhooks_total: number
    failed_deliveries: number
  } | null
  pending_approvals: {
    kind: string
    id: string
    title: string
    url: string
    created_at: string
  }[]
  upcoming_deadlines: {
    kind: string
    id: string
    title: string
    due_on: string
    overdue: boolean
    url: string
  }[]
  activity_timeline: {
    id: string
    action: string
    resource_kind: string
    outcome: string
    occurred_at: string
  }[]
}

interface SearchResponse {
  query: string
  category: string
  total: number
  items: {
    category: string
    id: string
    title: string
    subtitle: string
    status: string
    url: string
  }[]
}

export function DashboardPage() {
  const { state, can } = useAuth()
  const meta = useQuery({ queryKey: ['meta'], queryFn: getMeta })
  const canAi = can('ai.job.read')
  const canAudit = can('audit.read')

  const dashboard = useQuery({
    queryKey: ['workspace-dashboard'],
    queryFn: () => apiFetch<WorkspaceDashboard>('/api/v1/workspace/dashboard'),
    enabled: state.status === 'authenticated',
  })
  const aiOverview = useQuery({
    queryKey: ['dashboard-ai'],
    queryFn: getAiUsage,
    enabled: canAi,
  })

  // Global workspace search state
  const [searchInput, setSearchInput] = useState('')
  const [submittedQuery, setSubmittedQuery] = useState('')
  const [searchCategory, setSearchCategory] = useState('all')
  const [searchOffset, setSearchOffset] = useState(0)

  const searchQuery = useQuery({
    queryKey: ['workspace-search', submittedQuery, searchCategory, searchOffset],
    queryFn: () =>
      apiFetch<SearchResponse>(
        `/api/v1/workspace/search?q=${encodeURIComponent(submittedQuery)}&category=${encodeURIComponent(searchCategory)}&limit=10&offset=${searchOffset}`,
      ),
    enabled: submittedQuery.trim().length >= 2,
  })

  const handleSearch = (e: FormEvent) => {
    e.preventDefault()
    setSearchOffset(0)
    setSubmittedQuery(searchInput.trim())
  }

  const d = dashboard.data
  const userName = state.status === 'authenticated' ? state.me.user.display_name : 'User'
  const aiJobsPct =
    aiOverview.data && aiOverview.data.jobs_limit > 0
      ? Math.round((aiOverview.data.jobs_reserved / aiOverview.data.jobs_limit) * 100)
      : undefined

  const quickActions = [
    can('contract.create') && { label: 'Create Contract', to: '/contracts' },
    can('form.create') && { label: 'Create Form', to: '/forms' },
    can('vendor.manage') && { label: 'Add Vendor', to: '/vendors' },
    can('vendor.document.upload') && { label: 'Upload Document', to: '/vendors' },
    can('vault.item.create') && { label: 'Create Vault Item', to: '/vault' },
    can('user.invite') && { label: 'Invite Team Member', to: '/team' },
    (d?.pending_approvals?.length ?? 0) > 0 && {
      label: `Pending Approvals (${d?.pending_approvals.length ?? 0})`,
      to: d?.pending_approvals[0]?.url ?? '/contracts',
    },
  ].filter((x): x is { label: string; to: string } => Boolean(x))

  const riskDist = d?.vendors?.risk_distribution ?? {}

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
        <div className="relative z-10 flex flex-wrap items-center justify-between gap-6">
          <div className="max-w-2xl space-y-1.5">
            <p className="text-xs font-semibold tracking-wide text-[#F9D460]">
              Rooman Trust · Staff. Train. Build. Transform.
            </p>
            <h1 className="text-2xl font-bold tracking-tight text-white md:text-3xl">
              Workspace Governance Overview
            </h1>
            <p className="text-sm text-white/80">
              Welcome back, <span className="font-medium text-white">{userName}</span>. Unified
              tenant-isolated workspace across vendors, contracts, forms, vault, documents, and
              compliance.
            </p>
            <div className="flex flex-wrap items-center gap-2 pt-2">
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
          <LazyGovernanceScene
            variant="governance"
            className="hidden h-44 w-56 shrink-0 rounded-2xl border border-white/10 bg-white/5 md:block"
          />
        </div>
      </div>

      {meta.isError ? <Alert tone="danger">API unreachable. Is the backend running?</Alert> : null}
      {dashboard.isError ? (
        <Alert tone="danger">
          {dashboard.error instanceof ApiError
            ? dashboard.error.message
            : 'Unable to load workspace dashboard metrics.'}
        </Alert>
      ) : null}

      {/* Quick Actions & Global Workspace Search */}
      <div className="grid gap-4 lg:grid-cols-12">
        <Card className="p-5 lg:col-span-5">
          <h2 className="mb-3 text-sm font-semibold text-[var(--color-ink)]">Quick Actions</h2>
          {quickActions.length === 0 ? (
            <p className="text-xs text-[var(--color-ink-muted)]">
              No write actions permitted for your current role.
            </p>
          ) : (
            <div className="flex flex-wrap gap-2">
              {quickActions.map((qa) => (
                <Link
                  key={qa.label}
                  to={qa.to}
                  className="inline-flex items-center rounded-[var(--radius-pill)] border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-1.5 text-xs font-medium text-[var(--color-ink)] transition hover:border-[#2D7A3E] hover:text-[#2D7A3E]"
                >
                  {qa.label}
                </Link>
              ))}
            </div>
          )}
        </Card>

        <Card className="p-5 lg:col-span-7">
          <h2 className="mb-3 text-sm font-semibold text-[var(--color-ink)]">
            Global Workspace Search
          </h2>
          <form onSubmit={handleSearch} className="flex flex-wrap items-end gap-2">
            <div className="min-w-[180px] flex-1">
              <Input
                label="Search workspace"
                placeholder="Search contracts, vendors, forms, documents, vault metadata…"
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
              />
            </div>
            <div className="w-40">
              <Select
                label="Category"
                value={searchCategory}
                onChange={(e) => {
                  setSearchCategory(e.target.value)
                  setSearchOffset(0)
                }}
              >
                <option value="all">All modules</option>
                <option value="contracts">Contracts</option>
                <option value="forms">Forms</option>
                <option value="submissions">Submissions</option>
                <option value="vendors">Vendors</option>
                <option value="documents">Documents</option>
                <option value="vault">Vault (metadata)</option>
                <option value="users">Team Members</option>
              </Select>
            </div>
            <Button type="submit" disabled={searchInput.trim().length < 2}>
              Search
            </Button>
          </form>

          {submittedQuery.length >= 2 && (
            <div className="mt-3 space-y-2 border-t border-[var(--color-border)] pt-3">
              {searchQuery.isPending ? (
                <p className="text-xs text-[var(--color-ink-muted)]">Searching…</p>
              ) : searchQuery.isError ? (
                <Alert tone="danger">
                  {searchQuery.error instanceof ApiError
                    ? searchQuery.error.message
                    : 'Search failed'}
                </Alert>
              ) : (searchQuery.data?.items.length ?? 0) === 0 ? (
                <p className="text-xs text-[var(--color-ink-muted)]">
                  No results for &ldquo;{submittedQuery}&rdquo;.
                </p>
              ) : (
                <>
                  <p className="text-xs text-[var(--color-ink-muted)]">
                    Showing {searchQuery.data?.items.length} of {searchQuery.data?.total} results
                  </p>
                  <div className="divide-y divide-[var(--color-border)]">
                    {searchQuery.data?.items.map((hit) => (
                      <Link
                        key={`${hit.category}-${hit.id}`}
                        to={hit.url}
                        className="flex items-center justify-between gap-2 py-2 text-xs hover:bg-[var(--color-surface)]"
                      >
                        <div>
                          <Badge tone="neutral">{hit.category}</Badge>{' '}
                          <span className="font-medium text-[var(--color-ink)]">{hit.title}</span>{' '}
                          <span className="text-[var(--color-ink-muted)]">{hit.subtitle}</span>
                        </div>
                        <Badge tone="info">{hit.status}</Badge>
                      </Link>
                    ))}
                  </div>
                  {(searchQuery.data?.total ?? 0) > 10 && (
                    <div className="flex items-center gap-2 pt-1">
                      <Button
                        type="button"
                        variant="secondary"
                        disabled={searchOffset === 0}
                        onClick={() => setSearchOffset((o) => Math.max(0, o - 10))}
                      >
                        Previous
                      </Button>
                      <Button
                        type="button"
                        variant="secondary"
                        disabled={searchOffset + 10 >= (searchQuery.data?.total ?? 0)}
                        onClick={() => setSearchOffset((o) => o + 10)}
                      >
                        Next
                      </Button>
                    </div>
                  )}
                </>
              )}
            </div>
          )}
        </Card>
      </div>

      {/* KPI Summary Strip */}
      <StaggerGrid className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
        <StatCard
          label="Vendors"
          value={d?.vendors ? d.vendors.total : dashboard.isPending ? '…' : '—'}
          hint={
            d?.vendors
              ? `${d.vendors.active} active · ${d.vendors.pending_reviews} pending`
              : 'No access'
          }
          accent="blue"
          icon={<IconVendors className="h-5 w-5" />}
        />
        <StatCard
          label="Contracts"
          value={d?.contracts ? d.contracts.total : dashboard.isPending ? '…' : '—'}
          hint={
            d?.contracts
              ? `${d.contracts.active} active · ${d.contracts.expiring_soon} expiring`
              : 'No access'
          }
          accent="brand"
          icon={<IconContracts className="h-5 w-5" />}
        />
        <StatCard
          label="Forms"
          value={d?.forms ? d.forms.total : dashboard.isPending ? '…' : '—'}
          hint={
            d?.forms
              ? `${d.forms.published} published · ${d.forms.submissions_total} submissions`
              : 'No access'
          }
          accent="success"
          icon={<IconForms className="h-5 w-5" />}
        />
        <StatCard
          label="Vault Secrets"
          value={d?.vault ? d.vault.total_active : dashboard.isPending ? '…' : '—'}
          hint={
            d?.vault
              ? `${d.vault.expiring_soon} due · ${d.vault.security_alerts} alerts`
              : 'No access'
          }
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
          label="Privacy & Compliance"
          value={d?.privacy ? d.privacy.open_dsars : dashboard.isPending ? '…' : '—'}
          hint={
            d?.privacy
              ? `${d.privacy.unresolved_findings} findings · ${d.privacy.upcoming_deadlines} due`
              : 'No access'
          }
          accent="warning"
          icon={<IconCompliance className="h-5 w-5" />}
        />
      </StaggerGrid>

      {/* Live Governance Visualizations */}
      <RevealSection>
        <div className="grid gap-5 lg:grid-cols-3">
          <Card className="p-6">
            <div className="mb-4 flex items-center justify-between">
              <div>
                <h2 className="text-base font-semibold text-[var(--color-ink)]">
                  Vendor Risk Distribution
                </h2>
                <p className="text-xs text-[var(--color-ink-muted)]">
                  Active portfolio risk tier breakdown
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
              centerValue={d?.vendors?.total ?? 0}
              centerLabel="Vendors"
              emptyLabel="No vendor records yet."
              segments={[
                { label: 'Low', value: riskDist.low ?? 0, color: '#2D7A3E' },
                { label: 'Medium', value: riskDist.medium ?? 0, color: '#508CCC' },
                { label: 'High', value: riskDist.high ?? 0, color: '#F79E33' },
                { label: 'Critical', value: riskDist.critical ?? 0, color: '#D9383A' },
                { label: 'Unrated', value: riskDist.unrated ?? 0, color: '#94A3B8' },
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
                  Module Health &amp; Operations
                </h2>
                <p className="text-xs text-[var(--color-ink-muted)]">
                  Documents, obligations, Vault &amp; webhooks
                </p>
              </div>
              <Link
                to="/security-dashboard"
                className="text-xs font-semibold text-[#1A1C1E] underline hover:text-[#2D7A3E]"
              >
                Security
              </Link>
            </div>
            <HorizontalBarChart
              emptyLabel="No module telemetry available."
              items={[
                { label: 'Documents Stored', value: d?.documents?.total ?? 0, color: '#1A1C1E' },
                {
                  label: 'Overdue Obligations',
                  value: d?.contracts?.overdue_obligations ?? 0,
                  color: '#F79E33',
                },
                {
                  label: 'Vault Rotation Failures',
                  value: d?.vault?.rotation_failures ?? 0,
                  color: '#D9383A',
                },
                {
                  label: 'Failed Webhooks',
                  value: d?.integrations?.failed_deliveries ?? 0,
                  color: '#6D73C2',
                },
              ]}
            />
          </Card>
        </div>
      </RevealSection>

      {/* Pending Approvals & Upcoming Deadlines */}
      <div className="grid gap-5 lg:grid-cols-2">
        <Card className="p-6">
          <h2 className="mb-3 text-base font-semibold text-[var(--color-ink)]">
            Pending Approvals
          </h2>
          {(d?.pending_approvals.length ?? 0) === 0 ? (
            <p className="text-sm text-[var(--color-ink-muted)]">No approvals awaiting action.</p>
          ) : (
            <div className="divide-y divide-[var(--color-border)]">
              {d?.pending_approvals.map((ap) => (
                <Link
                  key={`${ap.kind}-${ap.id}`}
                  to={ap.url}
                  className="flex items-center justify-between gap-2 py-2.5 text-sm hover:bg-[var(--color-surface)]"
                >
                  <div>
                    <span className="font-medium text-[var(--color-ink)]">{ap.title}</span>
                    <p className="text-xs text-[var(--color-ink-muted)]">{ap.kind}</p>
                  </div>
                  <Badge tone="warning">Pending</Badge>
                </Link>
              ))}
            </div>
          )}
        </Card>

        <Card className="p-6">
          <h2 className="mb-3 text-base font-semibold text-[var(--color-ink)]">
            Upcoming Deadlines
          </h2>
          {(d?.upcoming_deadlines.length ?? 0) === 0 ? (
            <p className="text-sm text-[var(--color-ink-muted)]">No upcoming deadlines.</p>
          ) : (
            <div className="divide-y divide-[var(--color-border)]">
              {d?.upcoming_deadlines.map((dl) => (
                <Link
                  key={`${dl.kind}-${dl.id}`}
                  to={dl.url}
                  className="flex items-center justify-between gap-2 py-2.5 text-sm hover:bg-[var(--color-surface)]"
                >
                  <div>
                    <span className="font-medium text-[var(--color-ink)]">{dl.title}</span>
                    <p className="text-xs text-[var(--color-ink-muted)]">Due {dl.due_on}</p>
                  </div>
                  <Badge tone={dl.overdue ? 'danger' : 'info'}>
                    {dl.overdue ? 'Overdue' : 'Upcoming'}
                  </Badge>
                </Link>
              ))}
            </div>
          )}
        </Card>
      </div>

      {/* Recent Contracts & Documents */}
      <div className="grid gap-5 lg:grid-cols-2">
        <Card className="p-6">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-base font-semibold text-[var(--color-ink)]">Recent Contracts</h2>
            <Link to="/contracts" className="text-xs font-semibold text-[#2563eb] hover:underline">
              All contracts
            </Link>
          </div>
          {(d?.contracts?.recent.length ?? 0) === 0 ? (
            <p className="text-sm text-[var(--color-ink-muted)]">No contracts yet.</p>
          ) : (
            <div className="divide-y divide-[var(--color-border)]">
              {d?.contracts?.recent.map((c) => (
                <Link
                  key={c.id}
                  to={`/contracts/${c.id}`}
                  className="flex items-center justify-between gap-2 py-2.5 text-sm hover:bg-[var(--color-surface)]"
                >
                  <span className="font-medium text-[var(--color-ink)]">{c.title}</span>
                  <Badge tone={c.status === 'active' ? 'success' : 'neutral'}>{c.status}</Badge>
                </Link>
              ))}
            </div>
          )}
        </Card>

        <Card className="p-6">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-base font-semibold text-[var(--color-ink)]">Recent Documents</h2>
            <Link to="/vendors" className="text-xs font-semibold text-[#2563eb] hover:underline">
              Vendor docs
            </Link>
          </div>
          {(d?.documents?.recent.length ?? 0) === 0 ? (
            <p className="text-sm text-[var(--color-ink-muted)]">No documents uploaded yet.</p>
          ) : (
            <div className="divide-y divide-[var(--color-border)]">
              {d?.documents?.recent.map((doc) => (
                <Link
                  key={doc.id}
                  to={doc.url}
                  className="flex items-center justify-between gap-2 py-2.5 text-sm hover:bg-[var(--color-surface)]"
                >
                  <span className="font-medium text-[var(--color-ink)]">{doc.filename}</span>
                  <Badge tone="neutral">{doc.status}</Badge>
                </Link>
              ))}
            </div>
          )}
        </Card>
      </div>

      {/* Recent Audit Activity */}
      <RevealSection delay={0.05}>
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
          ) : dashboard.isPending ? (
            <p className="text-sm text-[var(--color-ink-muted)]">Loading recent events…</p>
          ) : (d?.activity_timeline.length ?? 0) === 0 ? (
            <p className="text-sm text-[var(--color-ink-muted)]">No audit events recorded yet.</p>
          ) : (
            <div className="divide-y divide-[var(--color-border)]">
              {d?.activity_timeline.map((ev) => (
                <div
                  key={ev.id}
                  className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-sm"
                >
                  <div className="flex items-center gap-2.5">
                    <Badge tone={ev.outcome === 'success' ? 'success' : 'warning'}>
                      {ev.outcome}
                    </Badge>
                    <span className="font-medium text-[var(--color-ink)]">{ev.action}</span>
                    <span className="text-xs text-[var(--color-ink-muted)]">
                      {ev.resource_kind}
                    </span>
                  </div>
                  <span className="tabular-nums text-xs text-[var(--color-ink-muted)]">
                    {new Date(ev.occurred_at).toLocaleString()}
                  </span>
                </div>
              ))}
            </div>
          )}
        </Card>
      </RevealSection>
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
