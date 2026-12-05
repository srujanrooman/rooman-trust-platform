import { Navigate, NavLink, Outlet } from 'react-router-dom'
import { useAuth } from '../services/auth'

/** Navigation mirrors the Step 11 UI spec. Items hidden here are a UX hint only; the server enforces permissions. */
export const NAV_ITEMS = [
  { to: '/', label: 'Dashboard' },
  { to: '/vendors', label: 'Vendors', permission: 'vendor.read' },
  { to: '/contracts', label: 'Contracts', permission: 'contract.read' },
  {
    to: '/forms',
    label: 'Forms',
    anyPermission: ['form.read', 'form.submit', 'form.build', 'form.review'],
  },
  {
    to: '/vault',
    label: 'Vault',
    anyPermission: [
      'vault.item.read_meta',
      'vault.item.create',
      'vault.item.request_access',
      'vault.item.grant',
      'vault.item.reveal',
    ],
  },
  {
    to: '/ai-review',
    label: 'Trust AI',
    anyPermission: ['ai.job.read', 'ai.job.create', 'ai.result.review', 'tenant.admin'],
  },
  {
    to: '/compliance',
    label: 'Compliance',
    anyPermission: [
      'privacy.read',
      'privacy.request.manage',
      'privacy.hold.manage',
      'privacy.retention.manage',
      'privacy.inventory.manage',
      'privacy.evidence.manage',
    ],
  },
  { to: '/audit', label: 'Audit' },
  { to: '/team', label: 'Team', permission: 'user.read' },
  { to: '/settings', label: 'Settings' },
] as const

export function Shell() {
  const { state, can, logout } = useAuth()
  if (state.status === 'loading') return <p className="p-8">Loading…</p>
  if (state.status === 'anonymous') return <Navigate to="/login" replace />
  return (
    <div className="flex min-h-screen flex-col md:flex-row">
      <nav aria-label="Primary" className="w-full bg-slate-900 p-4 text-white md:w-56">
        <div className="mb-4 text-lg font-semibold md:mb-6">Rooman Trust</div>
        <ul className="flex flex-wrap gap-1 md:block md:space-y-1">
          {NAV_ITEMS.filter((item) => {
            if ('permission' in item) return can(item.permission)
            if ('anyPermission' in item) return item.anyPermission.some((p) => can(p))
            return true
          }).map((item) => (
            <li key={item.to}>
              <NavLink
                to={item.to}
                end={item.to === '/'}
                className={({ isActive }) =>
                  `block rounded px-3 py-2 ${isActive ? 'bg-brand' : 'hover:bg-slate-800'}`
                }
              >
                {item.label}
              </NavLink>
            </li>
          ))}
        </ul>
        <div className="mt-8 border-t border-slate-700 pt-4 text-sm">
          <div className="font-medium">{state.me.tenant.name}</div>
          <div className="text-slate-300">{state.me.user.email}</div>
          <button type="button" className="mt-2 underline" onClick={() => void logout()}>
            Sign out
          </button>
        </div>
      </nav>
      <main className="min-w-0 flex-1 p-4 md:p-8">
        <Outlet />
      </main>
    </div>
  )
}
