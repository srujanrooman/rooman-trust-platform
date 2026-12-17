import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { routes } from '../../app/App'
import { setAccessToken } from '../../services/api'
import { AuthProvider } from '../../services/auth'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const SESSION = { access_token: 'tok', expires_in: 900, tenant_id: 't1', organizations: [] }
const me = (permissions: string[], roles: string[] = ['tenant_admin']) => ({
  user: { id: 'u1', email: 'reviewer@acme.test', display_name: 'Reviewer', email_verified: true },
  tenant: { id: 't1', name: 'Acme', slug: 'acme' },
  roles,
  permissions,
  is_platform_admin: false,
})

type FetchMock = (url: string, init?: RequestInit) => Response | Promise<Response>

function stubApi(handlers: Record<string, FetchMock>) {
  const fn = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const raw = typeof input === 'string' ? input : input.toString()
    const path = raw.replace(/^https?:\/\/[^/]+/, '')
    if (path === '/api/v1/auth/refresh') return Promise.resolve(json(SESSION))
    const key = Object.keys(handlers).find((k) => path === k || path.startsWith(k + '?'))
    const handler = key ? handlers[key] : undefined
    if (handler) return Promise.resolve(handler(path, init))
    return Promise.resolve(json({ title: 'Not found' }, 404))
  })
  vi.stubGlobal('fetch', fn)
  return fn
}

function renderAt(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  return render(
    <QueryClientProvider client={client}>
      <AuthProvider>
        <RouterProvider router={router} />
      </AuthProvider>
    </QueryClientProvider>,
  )
}

const INCIDENT = {
  id: 'i1',
  title: 'Laptop lost',
  severity: 'high',
  status: 'assessing',
  notification_deadline: '2027-01-08T09:00:00Z',
  hours_remaining: 20,
  overdue: false,
  late_notification: false,
}

describe('Privacy depth page', () => {
  beforeEach(() => setAccessToken(null))
  afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
  })

  it('lets an officer record a notification decision and shows the clock', async () => {
    const fn = stubApi({
      '/api/v1/auth/me': () =>
        json(
          me(
            ['privacy.read', 'privacy.incident.manage', 'privacy.decision.sign'],
            ['compliance_officer'],
          ),
        ),
      '/api/v1/privacy/incidents': () => json({ items: [INCIDENT] }),
      '/api/v1/privacy/incidents/i1/decide-notification': () =>
        json({ ...INCIDENT, status: 'notification_required' }),
      '/api/v1/privacy/dpias/screening': () => json({ items: [] }),
      '/api/v1/privacy/dpias': () => json({ items: [] }),
    })
    renderAt('/compliance/incidents')
    const user = userEvent.setup()
    expect(await screen.findByText(/20 h left to the deadline/)).toBeInTheDocument()
    await user.type(screen.getByLabelText('Decision reason'), '40 people exposed')
    await user.click(screen.getByRole('button', { name: 'Notification required' }))
    await waitFor(() =>
      expect(
        fn.mock.calls.some((c) => String(c[0]).endsWith('/incidents/i1/decide-notification')),
      ).toBe(true),
    )
  })

  it('hides decision controls without privacy.decision.sign and flags overdue', async () => {
    stubApi({
      '/api/v1/auth/me': () => json(me(['privacy.read', 'privacy.incident.manage'], ['employee'])),
      '/api/v1/privacy/incidents': () =>
        json({ items: [{ ...INCIDENT, overdue: true, hours_remaining: -5 }] }),
      '/api/v1/privacy/dpias/screening': () => json({ items: [] }),
      '/api/v1/privacy/dpias': () => json({ items: [] }),
    })
    renderAt('/compliance/incidents')
    expect(await screen.findByText(/OVERDUE/)).toBeInTheDocument()
    expect(screen.getByText(/5 h past the deadline/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Notification required' })).toBeNull()
  })
})
