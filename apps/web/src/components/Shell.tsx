import { NavLink, Outlet } from 'react-router-dom'

/** Navigation mirrors the Step 11 UI spec. Visibility will be permission-filtered in Step 13. */
export const NAV_ITEMS = [
  { to: '/', label: 'Dashboard' },
  { to: '/vendors', label: 'Vendors' },
  { to: '/contracts', label: 'Contracts' },
  { to: '/forms', label: 'Forms' },
  { to: '/vault', label: 'Vault' },
  { to: '/ai-review', label: 'AI Review' },
  { to: '/compliance', label: 'Compliance' },
  { to: '/audit', label: 'Audit' },
  { to: '/settings', label: 'Settings' },
] as const

export function Shell() {
  return (
    <div className="flex min-h-screen">
      <nav aria-label="Primary" className="w-56 bg-slate-900 p-4 text-white">
        <div className="mb-6 text-lg font-semibold">Rooman Trust</div>
        <ul className="space-y-1">
          {NAV_ITEMS.map((item) => (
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
      </nav>
      <main className="flex-1 p-8">
        <Outlet />
      </main>
    </div>
  )
}
