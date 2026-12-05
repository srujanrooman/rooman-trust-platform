import type { ReactNode } from 'react'
import { NavLink } from 'react-router-dom'
import { useAuth } from '../../services/auth'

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
      <section>
        <h1 className="mb-2 text-2xl font-semibold">Privacy &amp; Compliance</h1>
        <p role="alert" className="text-sm text-slate-700">
          You do not have permission to access Privacy &amp; Compliance.
        </p>
      </section>
    )
  }

  const canRead = can('privacy.read')
  const linkCls = ({ isActive }: { isActive: boolean }) =>
    `rounded px-3 py-1.5 text-sm font-medium ${
      isActive ? 'bg-brand text-white' : 'border bg-white text-slate-700 hover:bg-slate-100'
    }`

  return (
    <section className="space-y-4">
      <header className="flex flex-col gap-3 border-b border-slate-200 pb-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold">{title}</h1>
          <p className="text-sm text-slate-600">
            DSARs, legal holds, retention policies, processing records, controls, and evidence
            tracking.
          </p>
        </div>
        <nav aria-label="Compliance sections" className="flex flex-wrap gap-2">
          {(canRead || can('privacy.request.manage')) && (
            <NavLink to="/compliance" end className={linkCls}>
              DSARs
            </NavLink>
          )}
          {(canRead || can('privacy.evidence.manage')) && (
            <NavLink to="/compliance/controls" className={linkCls}>
              Controls &amp; Evidence
            </NavLink>
          )}
          {(canRead || can('privacy.hold.manage')) && (
            <NavLink to="/compliance/holds" className={linkCls}>
              Legal Holds
            </NavLink>
          )}
          {(canRead || can('privacy.retention.manage')) && (
            <NavLink to="/compliance/retention" className={linkCls}>
              Retention &amp; Assessments
            </NavLink>
          )}
          {(canRead || can('privacy.inventory.manage')) && (
            <NavLink to="/compliance/inventory" className={linkCls}>
              Processing Inventory
            </NavLink>
          )}
        </nav>
      </header>
      <div
        role="note"
        className="rounded border border-amber-300 bg-amber-50 px-4 py-2 text-xs text-amber-900"
      >
        Governance tracking only: this workspace does not provide legal advice, regulatory
        certification, or automated cross-module deletion.
      </div>
      {children}
    </section>
  )
}
