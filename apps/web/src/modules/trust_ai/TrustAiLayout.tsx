import type { ReactNode } from 'react'
import { NavLink } from 'react-router-dom'
import { useAuth } from '../../services/auth'
import { Alert } from '../../shared/theme'

export function TrustAiLayout({
  title = 'Trust AI',
  children,
}: {
  title?: string
  children: ReactNode
}) {
  const { can, state } = useAuth()
  const isExternal = state.status === 'authenticated' && state.me.roles.includes('external_vendor')
  const canReadJobs = can('ai.job.read')
  const canReview = can('ai.result.review') && !isExternal
  const canAdminSettings = can('tenant.admin')
  const hasAnyAiAccess =
    canReadJobs || can('ai.plan.read') || can('ai.job.create') || canReview || canAdminSettings

  if (!hasAnyAiAccess) {
    return (
      <section className="mx-auto max-w-6xl space-y-4">
        <h1 className="text-2xl font-semibold text-[var(--color-ink)]">Trust AI</h1>
        <Alert tone="danger">You do not have permission to access Trust AI.</Alert>
      </section>
    )
  }

  const linkCls = ({ isActive }: { isActive: boolean }) =>
    `rounded-[var(--radius-pill)] px-4 py-1.5 text-sm font-medium transition-all ${
      isActive
        ? 'bg-[#1A1C1E] text-white shadow-sm'
        : 'text-[var(--color-ink-muted)] hover:bg-white hover:text-[#1A1C1E]'
    }`

  return (
    <section className="mx-auto max-w-7xl space-y-6">
      <header className="flex flex-col gap-4 border-b border-[var(--color-border)] pb-5 lg:flex-row lg:items-end lg:justify-between">
        <div>
          <p className="text-xs font-semibold tracking-wide text-[#2D7A3E]">
            Rooman Trust · AI Governance
          </p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-[var(--color-ink)]">
            {title}
          </h1>
          <p className="mt-1 text-sm text-[var(--color-ink-muted)]">
            Task-specific AI workflows with human review, grounded citations, and tenant routing
            controls.
          </p>
        </div>
        <nav
          aria-label="Trust AI sections"
          className="inline-flex flex-wrap gap-1 rounded-xl border border-[var(--color-border)] bg-[var(--color-surface-subtle)] p-1"
        >
          {canReadJobs ? (
            <NavLink to="/ai-review" end className={linkCls}>
              Overview
            </NavLink>
          ) : null}
          {canReview ? (
            <NavLink to="/ai-review/queue" className={linkCls}>
              Review Queue
            </NavLink>
          ) : null}
          {can('ai.plan.read') ? (
            <NavLink to="/ai-review/plans" className={linkCls}>
              Action Plans
            </NavLink>
          ) : null}
          {canAdminSettings ? (
            <NavLink to="/ai-review/settings" className={linkCls}>
              AI Settings
            </NavLink>
          ) : null}
        </nav>
      </header>
      {children}
    </section>
  )
}
