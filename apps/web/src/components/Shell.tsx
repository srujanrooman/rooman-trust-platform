import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Navigate, NavLink, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '../services/auth'
import { Badge, BrandLogo, Breadcrumbs, type BreadcrumbItem } from '../shared/theme'
import { trapFocusKeyDown, useBodyScrollLock, useMediaQuery } from '../shared/theme/focusUtils'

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

const SEGMENT_LABELS: Record<string, string> = {
  vendors: 'Vendors',
  contracts: 'Contracts',
  templates: 'Templates',
  forms: 'Forms',
  'form-submissions': 'Submissions',
  submit: 'Submit',
  vault: 'Vault',
  'ai-review': 'Trust AI',
  queue: 'Review Queue',
  results: 'Result',
  settings: 'Settings',
  compliance: 'Compliance',
  requests: 'DSAR Requests',
  controls: 'Controls',
  holds: 'Legal Holds',
  retention: 'Retention',
  inventory: 'Data Inventory',
  audit: 'Audit',
  team: 'Team',
}

function buildBreadcrumbs(pathname: string): BreadcrumbItem[] {
  const base: BreadcrumbItem[] = [{ label: 'Rooman Trust', to: '/' }]
  if (pathname === '/') {
    return [...base, { label: 'Dashboard' }]
  }
  const segments = pathname.split('/').filter(Boolean)
  let acc = ''
  segments.forEach((seg, index) => {
    acc += `/${seg}`
    const isLast = index === segments.length - 1
    const label = SEGMENT_LABELS[seg] ?? (seg.length > 16 ? `${seg.slice(0, 8)}…` : seg)
    base.push(isLast ? { label } : { label, to: acc })
  })
  return base
}

export function Shell() {
  const { state, can, logout } = useAuth()
  const location = useLocation()
  const [drawerOpen, setDrawerOpen] = useState(false)
  const isMobile = useMediaQuery('(max-width: 767px)')
  const menuButtonRef = useRef<HTMLButtonElement>(null)
  const closeButtonRef = useRef<HTMLButtonElement>(null)
  const drawerRef = useRef<HTMLDivElement>(null)
  const wasDrawerOpenRef = useRef(false)

  const closeDrawer = useCallback((restoreFocus = true) => {
    setDrawerOpen(false)
    if (restoreFocus) {
      requestAnimationFrame(() => menuButtonRef.current?.focus())
    }
  }, [])

  useEffect(() => {
    setDrawerOpen(false)
  }, [location.pathname])

  useEffect(() => {
    if (!isMobile && drawerOpen) {
      setDrawerOpen(false)
    }
  }, [isMobile, drawerOpen])

  useBodyScrollLock(isMobile && drawerOpen)

  // Exclude closed mobile drawer links from keyboard focus & assistive tech
  useEffect(() => {
    const el = drawerRef.current
    if (!el) return
    el.inert = isMobile && !drawerOpen
  }, [isMobile, drawerOpen, state.status])

  useEffect(() => {
    if (isMobile && drawerOpen) {
      wasDrawerOpenRef.current = true
      closeButtonRef.current?.focus()
    } else if (wasDrawerOpenRef.current) {
      wasDrawerOpenRef.current = false
      menuButtonRef.current?.focus()
    }
  }, [isMobile, drawerOpen])

  useEffect(() => {
    if (!isMobile || !drawerOpen) return
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        closeDrawer(true)
        return
      }
      if (drawerRef.current) {
        trapFocusKeyDown(e, drawerRef.current)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [isMobile, drawerOpen, closeDrawer])

  const breadcrumbs = useMemo(() => buildBreadcrumbs(location.pathname), [location.pathname])

  if (state.status === 'loading') return <p className="p-8">Loading…</p>
  if (state.status === 'anonymous') return <Navigate to="/login" replace />

  const visibleNavItems = NAV_ITEMS.filter((item) => {
    if ('permission' in item) return can(item.permission)
    if ('anyPermission' in item) return item.anyPermission.some((p) => can(p))
    return true
  })

  const primaryRole = state.me.is_platform_admin
    ? 'Platform Admin'
    : (state.me.roles[0] ?? 'Member').replace(/_/g, ' ')

  const isMobileModalOpen = isMobile && drawerOpen

  return (
    <div className="flex min-h-screen bg-[var(--color-surface)] text-[var(--color-ink)]">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-[var(--radius-control)] focus:bg-[var(--color-brand)] focus:px-3 focus:py-2 focus:text-sm focus:font-semibold focus:text-white"
      >
        Skip to main content
      </a>

      {isMobileModalOpen ? (
        <div
          aria-hidden="true"
          data-testid="mobile-nav-backdrop"
          className="fixed inset-0 z-30 bg-black/50 md:hidden"
          onClick={() => closeDrawer(true)}
        />
      ) : null}

      <div
        ref={drawerRef}
        id="primary-navigation"
        role={isMobileModalOpen ? 'dialog' : undefined}
        aria-modal={isMobileModalOpen ? true : undefined}
        aria-label={isMobileModalOpen ? 'Primary navigation' : undefined}
        className={`fixed inset-y-0 left-0 z-40 flex w-64 shrink-0 bg-[var(--color-brand)] text-[var(--color-brand-fg)] transition-transform duration-200 md:static md:w-56 md:translate-x-0 lg:w-60 ${
          drawerOpen ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <nav aria-label="Primary" className="flex w-full flex-col justify-between p-5">
          <div>
            <div className="mb-6 flex items-center justify-between gap-2">
              <BrandLogo variant="dark" />
              <button
                ref={closeButtonRef}
                type="button"
                aria-label="Close navigation"
                className="rounded-[var(--radius-control)] p-1.5 text-[#d1d5db] hover:bg-white/10 hover:text-white md:hidden"
                onClick={() => closeDrawer(true)}
              >
                ✕
              </button>
            </div>
            <ul className="space-y-1">
              {visibleNavItems.map((item) => (
                <li key={item.to}>
                  <NavLink
                    to={item.to}
                    end={item.to === '/'}
                    onClick={() => setDrawerOpen(false)}
                    className={({ isActive }) =>
                      `block rounded-[var(--radius-control)] px-3 py-2 text-sm font-medium transition-colors ${
                        isActive
                          ? 'bg-white text-[var(--color-brand)]'
                          : 'text-[#d1d5db] hover:bg-white/10 hover:text-white'
                      }`
                    }
                  >
                    {item.label}
                  </NavLink>
                </li>
              ))}
            </ul>
          </div>
          <div className="mt-8 border-t border-white/15 pt-4 text-sm">
            <div className="font-medium text-white">{state.me.tenant.name}</div>
            <div className="truncate text-[#d1d5db]">{state.me.user.email}</div>
            <button
              type="button"
              className="mt-2 rounded text-xs font-medium text-[#93c5fd] underline hover:text-white"
              onClick={() => void logout()}
            >
              Sign out
            </button>
          </div>
        </nav>
      </div>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex h-14 items-center justify-between gap-4 border-b border-[var(--color-border)] bg-[var(--color-surface-elevated)] px-4 md:px-8">
          <div className="flex min-w-0 items-center gap-3">
            <button
              ref={menuButtonRef}
              type="button"
              aria-label="Open navigation"
              aria-expanded={drawerOpen}
              aria-controls="primary-navigation"
              className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-[var(--radius-control)] border border-[var(--color-border-strong)] bg-[var(--color-surface-elevated)] text-[var(--color-ink)] hover:bg-[var(--color-surface-subtle)] md:hidden"
              onClick={() => setDrawerOpen((prev) => !prev)}
            >
              <span aria-hidden="true" className="text-base leading-none">
                ☰
              </span>
            </button>
            <Breadcrumbs items={breadcrumbs} />
          </div>
          <div className="hidden shrink-0 items-center gap-2 sm:flex">
            <span className="text-xs font-medium text-[var(--color-ink-muted)]">
              {state.me.user.display_name}
            </span>
            <Badge tone="neutral" className="capitalize">
              {primaryRole}
            </Badge>
          </div>
        </header>

        <main id="main-content" className="min-w-0 flex-1 p-4 md:p-8">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
