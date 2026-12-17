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

const FW = {
  id: 'f1',
  key: 'soc2',
  name: 'SOC 2 Trust Services Criteria',
  version: '2017',
  status: 'active',
  requirement_count: 2,
  evidence_max_age_days: 365,
}
const COVERAGE = {
  framework: FW,
  as_of: '2027-01-05',
  summary: { covered: 1, stale: 0, no_evidence: 0, unmapped: 1, total: 2, covered_pct: 50 },
  requirements: [
    {
      id: 'r1',
      ref: 'CC6.1',
      title: 'Logical access',
      state: 'covered',
      pending_suggestions: 0,
      evidence: { current: 1 },
    },
    {
      id: 'r2',
      ref: 'CC6.6',
      title: 'Data security',
      state: 'unmapped',
      pending_suggestions: 1,
      evidence: {},
    },
  ],
}
const SUGGESTION = {
  id: 'm1',
  control_id: 'c1',
  requirement_id: 'r2',
  status: 'suggested',
  origin: 'ai',
  method: 'lexical-overlap-v1',
  confidence: 0.4,
  rationale: 'shared terms: security',
}

describe('GRC frameworks page', () => {
  beforeEach(() => setAccessToken(null))
  afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
  })

  it('shows coverage and lets an officer approve a suggested mapping', async () => {
    const fn = stubApi({
      '/api/v1/auth/me': () =>
        json(
          me(
            ['privacy.read', 'privacy.evidence.manage', 'grc.mapping.decide'],
            ['compliance_officer'],
          ),
        ),
      '/api/v1/privacy/frameworks': () => json({ items: [FW] }),
      '/api/v1/privacy/frameworks/f1/coverage': () => json(COVERAGE),
      '/api/v1/privacy/mappings': () => json({ items: [SUGGESTION] }),
      '/api/v1/privacy/mappings/m1/decide': () => json({ ...SUGGESTION, status: 'approved' }),
    })
    renderAt('/compliance/frameworks')
    const user = userEvent.setup()
    await user.click(
      await screen.findByRole('button', { name: /SOC 2 Trust Services Criteria v2017/ }),
    )
    expect(await screen.findByText(/1 of 2 requirements covered \(50%\)/)).toBeInTheDocument()
    expect(screen.getByText('Not mapped')).toBeInTheDocument()
    expect(screen.getByText(/shared terms: security/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Approve mapping' }))
    await waitFor(() =>
      expect(fn.mock.calls.some((c) => String(c[0]).endsWith('/mappings/m1/decide'))).toBe(true),
    )
  })

  it('hides decision buttons without grc.mapping.decide', async () => {
    stubApi({
      '/api/v1/auth/me': () => json(me(['privacy.read'], ['employee'])),
      '/api/v1/privacy/frameworks': () => json({ items: [FW] }),
      '/api/v1/privacy/frameworks/f1/coverage': () => json(COVERAGE),
      '/api/v1/privacy/mappings': () => json({ items: [SUGGESTION] }),
    })
    renderAt('/compliance/frameworks')
    const user = userEvent.setup()
    await user.click(
      await screen.findByRole('button', { name: /SOC 2 Trust Services Criteria v2017/ }),
    )
    await screen.findByText(/shared terms: security/)
    expect(screen.queryByRole('button', { name: 'Approve mapping' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Suggest mappings' })).toBeNull()
  })
})
