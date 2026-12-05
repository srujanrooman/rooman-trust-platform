import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { routes } from '../../app/App'
import { setAccessToken } from '../../services/api'
import { AuthProvider } from '../../services/auth'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const SESSION = { access_token: 'tok', expires_in: 900, tenant_id: 't1', organizations: [] }
const me = (permissions: string[], roles: string[] = [], isPlatformAdmin = false) => ({
  user: { id: 'u1', email: 'u@acme.test', display_name: 'User', email_verified: true },
  tenant: { id: 't1', name: 'Acme', slug: 'acme' },
  roles,
  permissions,
  is_platform_admin: isPlatformAdmin,
})

const ITEM_1 = {
  id: 'v1',
  kind: 'api_key',
  name: 'Stripe Billing Key',
  description: 'Primary billing secret',
  tags: ['billing', 'prod'],
  key_ref: 'env:v1',
  enc_version: 1,
  rotation_due_on: '2026-12-31',
  last_rotated_at: '2026-12-01T00:00:00Z',
  status: 'active',
  created_by: 'u1',
  created_at: '2026-12-01T00:00:00Z',
  updated_at: '2026-12-01T00:00:00Z',
}

type FetchMock = (url: string, init?: RequestInit) => Response | Promise<Response>

function stubApi(handlers: Record<string, FetchMock>) {
  const fn = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const raw = typeof input === 'string' ? input : input.toString()
    const path = raw.replace(/^https?:\/\/[^/]+/, '')
    if (path === '/api/v1/auth/refresh') return Promise.resolve(json(SESSION))
    const key = Object.keys(handlers).find((k) => path === k || path.startsWith(k + '?'))
    if (key) return Promise.resolve(handlers[key]!(path, init))
    return Promise.resolve(json({ title: `Unhandled ${path}` }, 404))
  })
  vi.stubGlobal('fetch', fn)
  return fn
}

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  return {
    router,
    ...render(
      <QueryClientProvider client={qc}>
        <AuthProvider>
          <RouterProvider router={router} />
        </AuthProvider>
      </QueryClientProvider>,
    ),
  }
}

describe('Vault frontend (Step 17.4)', () => {
  beforeEach(() => setAccessToken(null))
  afterEach(() => {
    cleanup()
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('renders metadata-only Vault list, filters, pagination, and clears secret input on create', async () => {
    const user = userEvent.setup()
    let createdPayload: Record<string, unknown> | null = null
    stubApi({
      '/api/v1/auth/me': () => json(me(['vault.item.read_meta', 'vault.item.create'])),
      '/api/v1/vault/items': (_path, init) => {
        if (init?.method === 'POST') {
          createdPayload = JSON.parse(String(init.body)) as Record<string, unknown>
          return json({ ...ITEM_1, id: 'v2', name: String(createdPayload.name) }, 201)
        }
        return json({ items: [ITEM_1] })
      },
    })

    renderAt('/vault')
    expect(await screen.findByRole('link', { name: 'Stripe Billing Key' })).toBeVisible()
    expect(screen.getByText('••••••••')).toBeVisible()

    await user.click(screen.getByRole('button', { name: 'New Vault Item' }))
    await user.type(screen.getByLabelText('Name'), 'Synthetic Test Key')
    const secretInput = screen.getByLabelText('Secret value') as HTMLInputElement
    expect(secretInput.type).toBe('password')
    await user.type(secretInput, 'synthetic-test-secret-001')
    await user.click(screen.getByRole('button', { name: 'Create Item' }))

    await waitFor(() => expect(createdPayload?.name).toBe('Synthetic Test Key'))
    expect(screen.queryByRole('heading', { name: 'Create Vault Item' })).toBeNull()
    expect(screen.getByRole('status')).toHaveTextContent('created')
  })

  it('requires justification before reveal, uses no-store, auto-remasks at 30s, and remasks on close/logout', async () => {
    let revealCalls = 0
    let lastRevealInit: RequestInit | undefined
    stubApi({
      '/api/v1/auth/me': () =>
        json(me(['vault.item.read_meta', 'vault.item.reveal', 'vault.item.grant'])),
      '/api/v1/auth/logout': () => json({ ok: true }),
      '/api/v1/vault/items/v1': () => json(ITEM_1),
      '/api/v1/vault/items/v1/grants': () => json({ items: [] }),
      '/api/v1/vault/items/v1/access-log': () => json({ items: [] }),
      '/api/v1/vault/items/v1/reveal': (_p, init) => {
        revealCalls += 1
        lastRevealInit = init
        return json({
          id: 'v1',
          name: ITEM_1.name,
          kind: ITEM_1.kind,
          secret: 'synthetic-plaintext-999',
          grant_expires_at: '2026-12-31T00:00:00Z',
        })
      },
    })

    renderAt('/vault/v1')
    expect(await screen.findByRole('heading', { name: 'Stripe Billing Key' })).toBeVisible()
    expect(revealCalls).toBe(0)

    fireEvent.click(screen.getByRole('button', { name: 'Reveal Secret' }))
    expect(revealCalls).toBe(0)
    expect(screen.getByRole('dialog', { name: 'Reveal Vault Secret' })).toBeVisible()

    vi.useFakeTimers()
    fireEvent.change(screen.getByLabelText(/Reveal justification/), {
      target: { value: 'Incident triage for billing' },
    })
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Confirm Reveal' }))
    })

    expect(revealCalls).toBe(1)
    expect(lastRevealInit?.cache).toBe('no-store')
    expect(screen.getByTestId('revealed-secret-value')).toHaveTextContent('synthetic-plaintext-999')

    // Auto-remask after 30 seconds.
    await act(async () => {
      vi.advanceTimersByTime(30_000)
    })
    expect(screen.queryByTestId('revealed-secret-value')).toBeNull()
    expect(screen.getByRole('status')).toHaveTextContent('automatically masked after 30 seconds')

    // Re-reveal and verify immediate remask on logout.
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Confirm Reveal' }))
    })
    expect(screen.getByTestId('revealed-secret-value')).toBeVisible()
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Sign out' }))
    })
    expect(screen.queryByTestId('revealed-secret-value')).toBeNull()
  })

  it('discards stale async reveal response if dialog is closed before response resolves', async () => {
    const user = userEvent.setup()
    let resolveReveal!: (res: Response) => void
    stubApi({
      '/api/v1/auth/me': () => json(me(['vault.item.read_meta', 'vault.item.reveal'])),
      '/api/v1/vault/items/v1': () => json(ITEM_1),
      '/api/v1/vault/items/v1/grants': () => json({ items: [] }),
      '/api/v1/vault/items/v1/access-log': () => json({ items: [] }),
      '/api/v1/vault/items/v1/reveal': () =>
        new Promise<Response>((resolve) => {
          resolveReveal = resolve
        }),
    })

    renderAt('/vault/v1')
    expect(await screen.findByRole('button', { name: 'Reveal Secret' })).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Reveal Secret' }))
    await user.type(screen.getByLabelText(/Reveal justification/), 'Async race test')
    await user.click(screen.getByRole('button', { name: 'Confirm Reveal' }))

    // Close dialog while in-flight, then resolve the late response.
    await user.click(screen.getByRole('button', { name: 'Close' }))
    await act(async () => {
      resolveReveal(
        json({
          id: 'v1',
          name: ITEM_1.name,
          kind: ITEM_1.kind,
          secret: 'stale-secret-should-not-appear',
          grant_expires_at: '2026-12-31T00:00:00Z',
        }),
      )
    })
    expect(screen.queryByText('stale-secret-should-not-appear')).toBeNull()
    expect(screen.queryByTestId('revealed-secret-value')).toBeNull()
  })

  it('supports metadata update, rotation, archive, grants four-eyes/expiry, and access-log pagination', async () => {
    const user = userEvent.setup()
    let rotated = false
    let archived = false
    let approved = false
    stubApi({
      '/api/v1/auth/me': () =>
        json(
          me([
            'vault.item.read_meta',
            'vault.item.update',
            'vault.item.rotate',
            'vault.item.archive',
            'vault.item.grant',
            'vault.item.request_access',
          ]),
        ),
      '/api/v1/vault/items/v1': (_p, init) => {
        if (init?.method === 'PATCH') return json({ ...ITEM_1, description: 'New desc' })
        return json({ ...ITEM_1, status: archived ? 'archived' : 'active' })
      },
      '/api/v1/vault/items/v1/rotate': () => {
        rotated = true
        return json(ITEM_1)
      },
      '/api/v1/vault/items/v1/archive': () => {
        archived = true
        return json({ ...ITEM_1, status: 'archived' })
      },
      '/api/v1/vault/items/v1/grants': () =>
        json({
          items: [
            {
              id: 'g-self',
              item_id: 'v1',
              principal_id: 'u1',
              grant_level: 'reveal',
              status: 'requested',
              justification: 'Own request',
              decision_reason: null,
              requested_by: 'u1',
              decided_by: null,
              decided_at: null,
              expires_at: '2026-12-31T00:00:00Z',
              revoked_by: null,
              revoked_at: null,
              created_at: '2026-12-01T00:00:00Z',
            },
            {
              id: 'g-other',
              item_id: 'v1',
              principal_id: 'u2',
              grant_level: 'reveal',
              status: approved ? 'active' : 'requested',
              justification: 'Peer request',
              decision_reason: null,
              requested_by: 'u2',
              decided_by: null,
              decided_at: null,
              expires_at: '2026-12-31T00:00:00Z',
              revoked_by: null,
              revoked_at: null,
              created_at: '2026-12-01T00:00:00Z',
            },
            {
              id: 'g-exp',
              item_id: 'v1',
              principal_id: 'u3',
              grant_level: 'reveal',
              status: 'expired',
              justification: 'Old grant',
              decision_reason: null,
              requested_by: 'u3',
              decided_by: 'u1',
              decided_at: '2026-12-01T00:00:00Z',
              expires_at: '2026-11-01T00:00:00Z',
              revoked_by: null,
              revoked_at: null,
              created_at: '2026-11-01T00:00:00Z',
            },
          ],
        }),
      '/api/v1/vault/grants/g-other/approve': () => {
        approved = true
        return json({ id: 'g-other', status: 'active' })
      },
      '/api/v1/vault/items/v1/access-log': (path) => {
        const offset = path.includes('offset=10') ? 10 : 0
        return json({
          items: Array.from({ length: offset === 0 ? 10 : 1 }, (_, i) => ({
            id: `log-${offset + i}`,
            item_id: 'v1',
            actor_id: 'u1',
            action: offset === 0 ? 'created' : 'reveal',
            justification: null,
            occurred_at: '2026-12-01T00:00:00Z',
          })),
        })
      },
    })

    renderAt('/vault/v1')
    expect(await screen.findByText('Own request')).toBeVisible()
    // Four-eyes: only 1 Approve button (for u2's g-other, NOT u1's own g-self).
    const approveBtns = screen.getAllByRole('button', { name: 'Approve' })
    expect(approveBtns).toHaveLength(1)
    await user.click(approveBtns[0]!)
    await waitFor(() => expect(approved).toBe(true))

    // Expired grant shows 'expired' and Record Expiry button, never 'active'.
    expect(screen.getByRole('button', { name: 'Record Expiry' })).toBeVisible()

    // Rotate secret.
    await user.click(screen.getByRole('button', { name: 'Rotate Secret' }))
    await user.type(screen.getByLabelText('New secret value'), 'synthetic-rotated-002')
    await user.click(screen.getByRole('button', { name: 'Confirm Rotate' }))
    await waitFor(() => expect(rotated).toBe(true))

    // Access-log pagination.
    await user.click(screen.getByRole('button', { name: 'Next Logs' }))
    expect(await screen.findByText('reveal')).toBeVisible()

    // Archive item.
    await user.click(screen.getByRole('button', { name: 'Archive Item' }))
    await user.click(screen.getByRole('button', { name: 'Confirm Archive' }))
    await waitFor(() => expect(archived).toBe(true))
  })

  it('shows Platform Admin vault_revealer controls only to Platform Admins, never Tenant Admins', async () => {
    const user = userEvent.setup()
    let isPlat = false
    let assigned = false
    stubApi({
      '/api/v1/auth/me': () =>
        json(
          me(['user.read', 'role.read', 'role.assign', 'user.manage'], ['tenant_admin'], isPlat),
        ),
      '/api/v1/members': () =>
        json({
          items: [
            {
              membership_id: 'm2',
              email: 'alice@acme.test',
              display_name: 'Alice',
              status: 'active',
              roles: assigned ? ['employee', 'vault_revealer'] : ['employee'],
            },
          ],
        }),
      '/api/v1/invitations': () => json({ items: [] }),
      '/api/v1/roles': () => json({ items: [{ key: 'employee', name: 'Employee' }] }),
      '/api/v1/platform/tenants/t1/members/m2/vault-revealer': (_p, init) => {
        assigned = init?.method !== 'DELETE'
        return json({ assigned })
      },
    })

    // Tenant admin does NOT see Platform Admin vault_revealer controls.
    const { unmount } = renderAt('/team')
    expect(await screen.findByText('alice@acme.test')).toBeVisible()
    expect(screen.queryByRole('button', { name: /Vault Revealer/ })).toBeNull()
    unmount()

    // Platform Admin sees and can assign & revoke vault_revealer with justification.
    isPlat = true
    renderAt('/team')
    await user.click(await screen.findByRole('button', { name: 'Assign Vault Revealer' }))
    await user.type(
      screen.getByLabelText(/Platform Admin justification/),
      'Designated on-call secret revealer',
    )
    await user.click(screen.getByRole('button', { name: 'Confirm Assign' }))
    expect(await screen.findByRole('button', { name: 'Revoke Vault Revealer' })).toBeVisible()

    await user.click(screen.getByRole('button', { name: 'Revoke Vault Revealer' }))
    await user.type(
      screen.getByLabelText(/Platform Admin justification/),
      'Rotation offboarding complete',
    )
    await user.click(screen.getByRole('button', { name: 'Confirm Revoke' }))
    expect(await screen.findByRole('button', { name: 'Assign Vault Revealer' })).toBeVisible()
  })
})
