import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Navigate, NavLink, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '../services/auth'
import { SmoothScrollProvider } from '../shared/motion'
import {
  Badge,
  BrandLogo,
  Breadcrumbs,
  IconAi,
  IconAudit,
  IconCompliance,
  IconContracts,
  IconDashboard,
  IconForms,
  IconSettings,
  IconTeam,
  IconVault,
  IconVendors,
  type BreadcrumbItem,
} from '../shared/theme'
import { trapFocusKeyDown, useBodyScrollLock, useMediaQuery } from '../shared/theme/focusUtils'

/** Navigation mirrors the Step 11 UI spec. Items hidden here are a UX hint only; the server enforces permissions. */
export const NAV_ITEMS = [
  { to: '/', label: 'Dashboard' },
  { to: '/vendors', label: 'Vendors', permission: 'vendor.read' },
  { to: '/documents', label: 'Documents', permission: 'document.read' },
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

function navIcon(to: string) {
  const cls = 'h-4 w-4 shrink-0'
  switch (to) {
    case '/':
      return <IconDashboard className={cls} />
    case '/vendors':
      return <IconVendors className={cls} />
    case '/contracts':
      return <IconContracts className={cls} />
    case '/forms':
      return <IconForms className={cls} />
    case '/vault':
      return <IconVault className={cls} />
    case '/ai-review':
      return <IconAi className={cls} />
    case '/compliance':
      return <IconCompliance className={cls} />
    case '/audit':
      return <IconAudit className={cls} />
    case '/team':
      return <IconTeam className={cls} />
    default:
      return <IconSettings className={cls} />
  }
}

const NAV_GROUPS: { title: string; paths: string[] }[] = [
  { title: 'Workspace', paths: ['/', '/vendors', '/documents', '/contracts', '/forms'] },
  { title: 'Security & AI', paths: ['/vault', '/ai-review', '/compliance'] },
  { title: 'Administration', paths: ['/audit', '/team', '/settings'] },
]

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
    <SmoothScrollProvider>
      <div className="flex min-h-screen overflow-x-clip bg-[var(--color-surface)] text-[var(--color-ink)]">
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
          className={`fixed inset-y-0 left-0 z-40 flex w-64 shrink-0 border-r border-white/10 bg-[#1A1C1E] text-white transition-transform duration-200 md:static md:w-60 md:translate-x-0 lg:w-64 ${
            drawerOpen ? 'translate-x-0' : '-translate-x-full'
          }`}
        >
          <nav aria-label="Primary" className="flex w-full flex-col justify-between p-4">
            <div className="space-y-5">
              <div className="flex items-center justify-between gap-2 px-1 pt-1">
                <BrandLogo variant="dark" />
                <button
                  ref={closeButtonRef}
                  type="button"
                  aria-label="Close navigation"
                  className="rounded-[var(--radius-control)] p-1.5 text-slate-300 hover:bg-white/10 hover:text-white md:hidden"
                  onClick={() => closeDrawer(true)}
                >
                  ✕
                </button>
              </div>
              <div className="space-y-4">
                {NAV_GROUPS.map((group) => {
                  const items = visibleNavItems.filter((item) => group.paths.includes(item.to))
                  if (items.length === 0) return null
                  return (
                    <div key={group.title}>
                      <p className="mb-1.5 px-3 text-xs font-semibold text-white/55">
                        {group.title}
                      </p>
                      <ul className="space-y-1">
                        {items.map((item) => (
                          <li key={item.to}>
                            <NavLink
                              to={item.to}
                              end={item.to === '/'}
                              onClick={() => setDrawerOpen(false)}
                              className={({ isActive }) =>
                                `flex items-center gap-2.5 rounded-[var(--radius-pill)] px-3.5 py-2 text-sm font-medium transition-colors ${
                                  isActive
                                    ? 'bg-[#2D7A3E] text-white shadow-sm'
                                    : 'text-white/80 hover:bg-white/10 hover:text-white'
                                }`
                              }
                            >
                              {navIcon(item.to)}
                              <span>{item.label}</span>
                            </NavLink>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )
                })}
              </div>
            </div>
            <div className="mt-6 rounded-xl border border-white/10 bg-white/5 p-3.5 text-sm">
              <div className="truncate font-semibold text-white">{state.me.tenant.name}</div>
              <div className="truncate text-xs text-slate-300">{state.me.user.email}</div>
              <button
                type="button"
                className="mt-2.5 inline-flex items-center rounded-md border border-white/15 bg-white/5 px-2.5 py-1 text-xs font-medium text-slate-200 transition-colors hover:bg-white/15 hover:text-white"
                onClick={() => void logout()}
              >
                Sign out
              </button>
            </div>
          </nav>
        </div>

        <div className="flex min-w-0 flex-1 flex-col">
          <header className="sticky top-0 z-20 flex h-15 items-center justify-between gap-4 border-b border-[var(--color-border)] bg-[var(--color-surface-elevated)]/95 px-4 backdrop-blur md:px-8">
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
            <div className="hidden shrink-0 items-center gap-3 sm:flex">
              <span className="inline-flex items-center gap-1.5 rounded-[var(--radius-pill)] bg-[#EFEFEF] px-3 py-1 text-xs font-medium text-[#1A1C1E]">
                <span className="h-2 w-2 rounded-full bg-[#4EBF5B]" aria-hidden="true" />
                Tenant Isolated
              </span>
              <span className="text-xs font-medium text-[var(--color-ink)]">
                {state.me.user.display_name}
              </span>
              <Badge tone="info" className="capitalize">
                {primaryRole}
              </Badge>
            </div>
          </header>

          <main id="main-content" className="min-w-0 flex-1 p-4 md:p-8">
            <Outlet />
          </main>
        </div>
      </div>
    </SmoothScrollProvider>
  )
}
