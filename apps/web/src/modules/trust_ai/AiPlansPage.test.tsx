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

const PLAN = {
  id: 'p1',
  title: 'Follow up on vendor review',
  goal: 'Do not forget the review',
  status: 'proposed',
  proposed_by_kind: 'ai',
  agent_key: null,
  requested_by: 'u2',
  decided_by: null,
  decision_reason: null,
  created_at: '2027-01-04T09:00:00Z',
  envelope: {
    understood: 'Create a follow-up task.',
    sources: [{ ref: 's1', kind: 'vendor', record_id: 'v1' }],
    verified: [{ text: 'Review is open.', source_ref: 's1' }],
    inferred: [{ text: 'Follow-up is useful.', basis: 'Open review' }],
    recommendation: 'Create the task.',
    needs_human: ['Confirm assignee'],
  },
  steps: [
    {
      id: 'st1',
      seq: 1,
      tool_key: 'workflow.create_task',
      tier: 3,
      args: { title: 'Follow up' },
      rationale: 'Keeps it moving',
      status: 'pending',
      result: null,
      error: null,
      verified: false,
      executed_at: null,
    },
  ],
  events: [
    {
      id: 'e1',
      event: 'proposed',
      actor_kind: 'ai',
      actor_id: 'u2',
      step_id: null,
      detail: {},
      created_at: '2027-01-04T09:00:00Z',
    },
  ],
}

describe('AI action plans page', () => {
  beforeEach(() => setAccessToken(null))
  afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
  })

  it('shows the envelope, steps and lets a decider approve', async () => {
    let approved = false
    const fn = stubApi({
      '/api/v1/auth/me': () => json(me(['ai.plan.read', 'ai.plan.decide', 'ai.plan.create'])),
      '/api/v1/ai/plans': () =>
        json({ items: [{ ...PLAN, status: approved ? 'approved' : 'proposed' }] }),
      '/api/v1/ai/plans/p1': () => json({ ...PLAN, status: approved ? 'approved' : 'proposed' }),
      '/api/v1/ai/plans/p1/approve': () => {
        approved = true
        return json({ ...PLAN, status: 'approved' })
      },
      '/api/v1/ai/ledger': () => json({ items: [] }),
    })
    renderAt('/ai-review/plans')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: /Follow up on vendor review/ }))
    expect(await screen.findByText(/Create a follow-up task\./)).toBeInTheDocument()
    expect(screen.getByText('Inferred (not verified)')).toBeInTheDocument()
    expect(screen.getByText(/workflow\.create_task/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Approve' }))
    await waitFor(() =>
      expect(fn.mock.calls.some((c) => String(c[0]).endsWith('/plans/p1/approve'))).toBe(true),
    )
    expect(await screen.findByRole('button', { name: 'Execute plan' })).toBeInTheDocument()
  })

  it('hides decision buttons without ai.plan.decide', async () => {
    stubApi({
      '/api/v1/auth/me': () => json(me(['ai.plan.read'], ['employee'])),
      '/api/v1/ai/plans': () => json({ items: [PLAN] }),
      '/api/v1/ai/plans/p1': () => json(PLAN),
      '/api/v1/ai/ledger': () => json({ items: [] }),
    })
    renderAt('/ai-review/plans')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: /Follow up on vendor review/ }))
    await screen.findByText(/Create a follow-up task\./)
    expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Execute plan' })).toBeNull()
  })
})
