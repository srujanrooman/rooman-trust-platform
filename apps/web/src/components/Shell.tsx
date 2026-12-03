import { Navigate, NavLink, Outlet } from 'react-router-dom'
import { useAuth } from '../services/auth'

/** Navigation mirrors the Step 11 UI spec. Items hidden here are a UX hint only; the server enforces permissions. */
export const NAV_ITEMS = [
  { to: '/', label: 'Dashboard' },
  { to: '/vendors', label: 'Vendors', permission: 'vendor.read' },
  { to: '/contracts', label: 'Contracts', permission: 'contract.read' },
  { to: '/forms', label: 'Forms' },
  { to: '/vault', label: 'Vault' },
  { to: '/ai-review', label: 'AI Review' },
  { to: '/compliance', label: 'Compliance' },
  { to: '/audit', label: 'Audit' },
  { to: '/team', label: 'Team', permission: 'user.read' },
  { to: '/settings', label: 'Settings' },
] as const

export function Shell() {
  const { state, can, logout } = useAuth()
  if (state.status === 'loading') return <p className="p-8">Loading…</p>
  if (state.status === 'anonymous') return <Navigate to="/login" replace />
  return (
    <div className="flex min-h-screen">
      <nav aria-label="Primary" className="w-56 bg-slate-900 p-4 text-white">
        <div className="mb-6 text-lg font-semibold">Rooman Trust</div>
        <ul className="space-y-1">
          {NAV_ITEMS.filter((item) => !('permission' in item) || can(item.permission)).map(
            (item) => (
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
            ),
          )}
        </ul>
        <div className="mt-8 border-t border-slate-700 pt-4 text-sm">
          <div className="font-medium">{state.me.tenant.name}</div>
          <div className="text-slate-300">{state.me.user.email}</div>
          <button type="button" className="mt-2 underline" onClick={() => void logout()}>
            Sign out
          </button>
        </div>
      </nav>
      <main className="flex-1 p-8">
        <Outlet />
      </main>
    </div>
  )
}
