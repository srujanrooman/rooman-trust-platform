import type { ReactNode } from 'react'
import { NavLink } from 'react-router-dom'
import { useAuth } from '../../services/auth'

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
      <section>
        <h1 className="mb-2 text-2xl font-semibold">Trust AI</h1>
        <p role="alert" className="text-sm text-slate-700">
          You do not have permission to access Trust AI.
        </p>
      </section>
    )
  }

  const linkCls = ({ isActive }: { isActive: boolean }) =>
    `rounded px-3 py-1.5 text-sm font-medium ${
      isActive ? 'bg-brand text-white' : 'bg-white text-slate-700 border hover:bg-slate-100'
    }`

  return (
    <section className="space-y-4">
      <header className="flex flex-col gap-3 border-b border-slate-200 pb-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold">{title}</h1>
          <p className="text-sm text-slate-600">
            Task-specific AI workflows with human review, grounded citations, and tenant routing
            controls.
          </p>
        </div>
        <nav aria-label="Trust AI sections" className="flex flex-wrap gap-2">
          {canReadJobs && (
            <NavLink to="/ai-review" end className={linkCls}>
              Overview
            </NavLink>
          )}
          {canReview && (
            <NavLink to="/ai-review/queue" className={linkCls}>
              Review Queue
            </NavLink>
          )}
          {canAdminSettings && (
            <NavLink to="/ai-review/settings" className={linkCls}>
              AI Settings
            </NavLink>
          )}
        </nav>
      </header>
      {children}
    </section>
  )
}
