import type { ReactNode } from 'react'
import { NavLink } from 'react-router-dom'
import { useAuth } from '../../services/auth'
import { Alert } from '../../shared/theme'

const PRIVACY_PERMISSIONS = [
  'privacy.read',
  'privacy.request.manage',
  'privacy.hold.manage',
  'privacy.retention.manage',
  'privacy.inventory.manage',
  'privacy.evidence.manage',
] as const

export function ComplianceLayout({
  title = 'Privacy & Compliance',
  children,
}: {
  title?: string
  children: ReactNode
}) {
  const { can, state } = useAuth()
  const isExternal = state.status === 'authenticated' && state.me.roles.includes('external_vendor')
  const hasPrivacyAccess = !isExternal && PRIVACY_PERMISSIONS.some((p) => can(p))

  if (!hasPrivacyAccess) {
    return (
      <section className="mx-auto max-w-6xl space-y-4">
        <h1 className="text-2xl font-semibold text-[var(--color-ink)]">Privacy &amp; Compliance</h1>
        <Alert tone="danger">You do not have permission to access Privacy &amp; Compliance.</Alert>
      </section>
    )
  }

  const canRead = can('privacy.read')
  const linkCls = ({ isActive }: { isActive: boolean }) =>
    `rounded-[var(--radius-pill)] px-4 py-1.5 text-sm font-medium transition-all ${
      isActive
        ? 'bg-[#1A1C1E] text-white shadow-sm'
        : 'text-[var(--color-ink-muted)] hover:bg-white hover:text-[#1A1C1E]'
    }`

  return (
    <section className="mx-auto max-w-7xl space-y-6">
      <header className="flex flex-col gap-4 border-b border-[var(--color-border)] pb-5 xl:flex-row xl:items-end xl:justify-between">
        <div>
          <p className="text-xs font-semibold tracking-wide text-[#2D7A3E]">
            Rooman Trust · DPDP &amp; Privacy
          </p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-[var(--color-ink)]">
            {title}
          </h1>
          <p className="mt-1 text-sm text-[var(--color-ink-muted)]">
            DSARs, legal holds, retention policies, processing records, controls, and evidence
            tracking.
          </p>
        </div>
        <nav
          aria-label="Compliance sections"
          className="inline-flex flex-wrap gap-1 rounded-xl border border-[var(--color-border)] bg-[var(--color-surface-subtle)] p-1"
        >
          {canRead || can('privacy.request.manage') ? (
            <NavLink to="/compliance" end className={linkCls}>
              DSARs
            </NavLink>
          ) : null}
          {canRead || can('privacy.evidence.manage') ? (
            <NavLink to="/compliance/controls" className={linkCls}>
              Controls &amp; Evidence
            </NavLink>
          ) : null}
          {canRead || can('privacy.evidence.manage') ? (
            <NavLink to="/compliance/frameworks" className={linkCls}>
              Frameworks
            </NavLink>
          ) : null}
          {canRead || can('privacy.incident.manage') || can('privacy.dpia.manage') ? (
            <NavLink to="/compliance/incidents" className={linkCls}>
              Incidents &amp; DPIAs
            </NavLink>
          ) : null}
          {canRead || can('privacy.hold.manage') ? (
            <NavLink to="/compliance/holds" className={linkCls}>
              Legal Holds
            </NavLink>
          ) : null}
          {canRead || can('privacy.retention.manage') ? (
            <NavLink to="/compliance/retention" className={linkCls}>
              Retention &amp; Assessments
            </NavLink>
          ) : null}
          {canRead || can('privacy.inventory.manage') ? (
            <NavLink to="/compliance/inventory" className={linkCls}>
              Processing Inventory
            </NavLink>
          ) : null}
        </nav>
      </header>
      <div
        role="note"
        className="rounded-[var(--radius-control)] border border-[var(--color-warning-fg)]/20 bg-[var(--color-warning-bg)] px-4 py-2.5 text-xs font-medium text-[var(--color-warning-fg)]"
      >
        Governance tracking only: this workspace does not provide legal advice, regulatory
        certification, or automated cross-module deletion.
      </div>
      {children}
    </section>
  )
}
