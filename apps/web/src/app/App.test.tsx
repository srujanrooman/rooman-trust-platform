import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, apiFetch, getAccessToken, setAccessToken } from '../services/api'
import { AuthProvider } from '../services/auth'
import { routes } from './App'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const SESSION = {
  access_token: 'tok-1',
  expires_in: 900,
  tenant_id: 't1',
  organizations: [{ tenant_id: 't1', name: 'Acme', slug: 'acme' }],
}
const ME = (permissions: string[]) => ({
  user: { id: 'u1', email: 'a@acme.test', display_name: 'A', email_verified: true },
  tenant: { id: 't1', name: 'Acme', slug: 'acme' },
  roles: ['tenant_admin'],
  permissions,
  is_platform_admin: false,
})

/** Routes fetch calls by path so each test declares only what the server would answer. */
function stubApi(handlers: Record<string, () => Response>) {
  const fetchMock = vi.fn((input: RequestInfo | URL) => {
    const path = new URL(String(input)).pathname
    const handler = handlers[path]
    return Promise.resolve(handler ? handler() : json({ title: 'Not found' }, 404))
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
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

beforeEach(() => setAccessToken(null))
afterEach(() => vi.unstubAllGlobals())

describe('authentication gate', () => {
  it('sends an anonymous visitor to the sign-in page', async () => {
    stubApi({ '/api/v1/auth/refresh': () => json({ title: 'no session' }, 401) })
    renderAt('/')
    expect(await screen.findByRole('heading', { name: /Sign in to Rooman Trust/ })).toBeVisible()
  })

  it('restores a session from the refresh cookie and shows the tenant', async () => {
    stubApi({
      '/api/v1/auth/refresh': () => json(SESSION),
      '/api/v1/auth/me': () => json(ME(['user.read'])),
      '/api/v1/meta': () =>
        json({ service: 'rooman-trust-api', version: '0.1.0', environment: 'test' }),
    })
    renderAt('/')
    expect(await screen.findByText('Acme')).toBeVisible()
    expect(screen.getByRole('navigation', { name: 'Primary' })).toBeVisible()
    expect(await screen.findByText(/rooman-trust-api v0.1.0/)).toBeVisible()
  })

  it('signs in with the form and keeps the access token in memory only', async () => {
    stubApi({
      '/api/v1/auth/refresh': () => json({ title: 'no session' }, 401),
      '/api/v1/auth/login': () => json(SESSION),
      '/api/v1/auth/me': () => json(ME([])),
      '/api/v1/meta': () => json({ service: 's', version: '1', environment: 'test' }),
    })
    const user = userEvent.setup()
    renderAt('/login')
    await user.type(await screen.findByLabelText('Email'), 'a@acme.test')
    await user.type(screen.getByLabelText('Password'), 'correct-horse-battery-42')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByText('Acme')).toBeVisible()
    expect(getAccessToken()).toBe('tok-1')
    expect(JSON.stringify({ ...localStorage })).not.toContain('tok-1')
    expect(JSON.stringify({ ...sessionStorage })).not.toContain('tok-1')
  })

  it('shows the server message for failed sign-in', async () => {
    stubApi({
      '/api/v1/auth/refresh': () => json({ title: 'x' }, 401),
      '/api/v1/auth/login': () =>
        json({ title: 'Invalid credentials', detail: 'email or password is incorrect' }, 401),
    })
    const user = userEvent.setup()
    renderAt('/login')
    await user.type(await screen.findByLabelText('Email'), 'a@acme.test')
    await user.type(screen.getByLabelText('Password'), 'whatever-password')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('email or password is incorrect')
  })
})

describe('permission-aware UI', () => {
  const authed = (permissions: string[], extra: Record<string, () => Response> = {}) =>
    stubApi({
      '/api/v1/auth/refresh': () => json(SESSION),
      '/api/v1/auth/me': () => json(ME(permissions)),
      ...extra,
    })

  it('hides the Team link and blocks the page without user.read', async () => {
    authed([])
    renderAt('/team')
    expect(await screen.findByText(/do not have permission/)).toBeVisible()
    expect(screen.queryByRole('link', { name: 'Team' })).not.toBeInTheDocument()
  })

  it('lists members and offers invitations to permitted users', async () => {
    authed(['user.read', 'user.invite', 'role.read'], {
      '/api/v1/members': () =>
        json({
          items: [
            {
              membership_id: 'm1',
              email: 'a@acme.test',
              display_name: 'A',
              status: 'active',
              roles: ['tenant_admin'],
            },
          ],
        }),
      '/api/v1/invitations': () => json({ items: [] }),
      '/api/v1/roles': () => json({ items: [{ key: 'employee', name: 'Employee' }] }),
    })
    renderAt('/team')
    expect(await screen.findByRole('cell', { name: 'a@acme.test' })).toBeVisible()
    expect(screen.getByRole('button', { name: 'Send invitation' })).toBeVisible()
    expect(screen.getByRole('link', { name: 'Team' })).toBeVisible()
  })

  it('renders module placeholders for authenticated users', async () => {
    authed([])
    renderAt('/vault')
    expect(await screen.findByRole('heading', { name: 'Vault' })).toBeVisible()
  })

  it('renders registration without a session', async () => {
    stubApi({ '/api/v1/auth/refresh': () => json({ title: 'x' }, 401) })
    renderAt('/register')
    expect(await screen.findByRole('heading', { name: /Create your organization/ })).toBeVisible()
  })
})

describe('api client', () => {
  it('maps problem+json errors to ApiError with correlation id', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ title: 'Forbidden', code: 'NO_ACCESS' }), {
          status: 403,
          headers: { 'X-Correlation-Id': 'cid-1' },
        }),
      ),
    )
    const error = await apiFetch('/x').catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 403, code: 'NO_ACCESS', correlationId: 'cid-1' })
  })

  it('refreshes once on 401 and retries with the new token', async () => {
    setAccessToken('old')
    const calls: string[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
        const path = new URL(String(input)).pathname
        const auth = new Headers(init?.headers).get('Authorization')
        calls.push(`${path}:${auth}`)
        if (path === '/api/v1/auth/refresh') {
          return Promise.resolve(json({ ...SESSION, access_token: 'new' }))
        }
        return Promise.resolve(
          auth === 'Bearer new' ? json({ ok: true }) : json({ title: 'x' }, 401),
        )
      }),
    )
    await expect(apiFetch<{ ok: boolean }>('/api/v1/members')).resolves.toEqual({ ok: true })
    expect(calls).toEqual([
      '/api/v1/members:Bearer old',
      '/api/v1/auth/refresh:null',
      '/api/v1/members:Bearer new',
    ])
  })

  it('drops the session when refresh fails', async () => {
    setAccessToken('old')
    stubApi({
      '/api/v1/members': () => json({ title: 'x' }, 401),
      '/api/v1/auth/refresh': () => json({ title: 'x' }, 401),
    })
    await expect(apiFetch('/api/v1/members')).rejects.toBeInstanceOf(ApiError)
    expect(getAccessToken()).toBeNull()
  })
})
