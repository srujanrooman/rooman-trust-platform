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
  const hasAnyAiAccess = canReadJobs || can('ai.job.create') || canReview || canAdminSettings

  if (!hasAnyAiAccess) {
    return (
      <section className="mx-auto max-w-6xl space-y-4">
        <h1 className="text-2xl font-semibold text-[var(--color-ink)]">Trust AI</h1>
        <Alert tone="danger">You do not have permission to access Trust AI.</Alert>
      </section>
    )
  }

  const linkCls = ({ isActive }: { isActive: boolean }) =>
    `rounded-[var(--radius-control)] px-3 py-1.5 text-sm font-medium transition-colors ${
      isActive
        ? 'bg-[var(--color-brand)] text-white'
        : 'border border-[var(--color-border-strong)] bg-[var(--color-surface-elevated)] text-[var(--color-ink-muted)] hover:bg-[var(--color-surface-subtle)] hover:text-[var(--color-ink)]'
    }`

  return (
    <section className="mx-auto max-w-6xl space-y-6">
      <header className="flex flex-col gap-3 border-b border-[var(--color-border)] pb-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-[var(--color-ink)]">{title}</h1>
          <p className="mt-1 text-sm text-[var(--color-ink-muted)]">
            Task-specific AI workflows with human review, grounded citations, and tenant routing
            controls.
          </p>
        </div>
        <nav aria-label="Trust AI sections" className="flex flex-wrap gap-2">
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
