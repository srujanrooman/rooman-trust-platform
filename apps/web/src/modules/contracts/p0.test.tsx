import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { routes } from '../../app/App'
import { setAccessToken } from '../../services/api'
import { AuthProvider } from '../../services/auth'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const SESSION = { access_token: 't', expires_in: 900, tenant_id: 't1', organizations: [] }
const me = (permissions: string[], roles: string[] = []) => ({
  user: { id: 'u', email: 'x@y.test', display_name: 'X', email_verified: true },
  tenant: { id: 't1', name: 'Acme', slug: 'acme' },
  roles,
  permissions,
  is_platform_admin: false,
})

const contract = (status: string) => ({
  id: 'c1',
  vendor_id: 'v1',
  title: 'Supply MSA 2026',
  contract_type: 'supplier_agreement',
  relationship_kind: 'original',
  parent_contract_id: null,
  status,
  value_amount: '50000.00',
  value_currency: 'INR',
  start_on: '2026-01-01',
  end_on: '2027-01-01',
  renewal_on: null,
  notice_days: null,
  current_version_id: 'cv1',
  current_version_no: 1,
  vendor_status_flag: 'active',
  status_reason: null,
  created_at: '2026-12-05T00:00:00Z',
  parties: [],
  signature_requests: [],
  versions: [
    {
      id: 'cv1',
      contract_id: 'c1',
      version_no: 1,
      body_text: 'Agreement body from the current version',
      summary: 'Initial',
      document_id: null,
      document_filename: null,
      document_status: 'none',
      scan_result: null,
      analysis_status: 'done',
      frozen: false,
      created_by: 'u',
      created_at: '2026-12-05T00:00:00Z',
    },
  ],
  clauses: [],
  approvals: [
    {
      id: 'ap1',
      stage_no: 1,
      stage_name: 'Commercial Review',
      required_role: 'procurement_manager',
      status: 'pending',
      approver_id: null,
      comment: null,
      decided_at: null,
    },
  ],
})

type Call = { path: string; method: string; body: unknown }

function stub(
  permissions: string[],
  status: string,
  extra: Record<string, () => Response> = {},
  roles: string[] = [],
): Call[] {
  const calls: Call[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const path = new URL(String(input)).pathname
      const method = init?.method ?? 'GET'
      if (method !== 'GET') {
        calls.push({ path, method, body: init?.body ? JSON.parse(String(init.body)) : null })
      }
      const h: Record<string, () => Response> = {
        '/api/v1/auth/refresh': () => json(SESSION),
        '/api/v1/auth/me': () => json(me(permissions, roles)),
        '/api/v1/contracts/c1': () => json(contract(status)),
        '/api/v1/contracts/c1/comments': () => json({ items: [] }),
        '/api/v1/contracts/c1/obligations': () => json({ items: [] }),
        '/api/v1/contracts/c1/negotiation-rounds': () => json({ items: [] }),
        '/api/v1/contracts/c1/redlines': () => json({ items: [] }),
        '/api/v1/contracts/c1/share-links': () => json({ items: [] }),
        '/api/v1/contracts/c1/activity': () => json({ items: [] }),
        '/api/v1/contracts/c1/approvals/1/delegate': () =>
          json({ id: 'ap1', stage_no: 1, delegated_to_user_id: 'u2' }),
        ...extra,
      }
      return Promise.resolve(h[path] ? h[path]() : json({ title: 'nf' }, 404))
    }),
  )
  return calls
}

function renderAt(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <AuthProvider>
        <RouterProvider router={createMemoryRouter(routes, { initialEntries: [path] })} />
      </AuthProvider>
    </QueryClientProvider>,
  )
}

beforeEach(() => setAccessToken(null))
afterEach(() => vi.unstubAllGlobals())

describe('P0 contract UI wiring', () => {
  it('delegates an approval stage through /approvals/{stage}/delegate', async () => {
    const calls = stub(['contract.read', 'contract.approve'], 'pending_approval')
    renderAt('/contracts/c1')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Delegate to user ID'), 'u2')
    await user.type(screen.getByLabelText('Delegate reason'), 'On leave')
    await user.click(screen.getByRole('button', { name: 'Delegate' }))
    await waitFor(() =>
      expect(calls).toContainEqual({
        path: '/api/v1/contracts/c1/approvals/1/delegate',
        method: 'POST',
        body: { to_user_id: 'u2', reason: 'On leave' },
      }),
    )
  })

  it('does not offer delegation without contract.approve or outside pending_approval', async () => {
    stub(['contract.read'], 'pending_approval')
    renderAt('/contracts/c1')
    await screen.findByRole('heading', { name: 'Supply MSA 2026' })
    expect(screen.queryByLabelText('Delegate to user ID')).not.toBeInTheDocument()
  })

  it('shows the negotiation section with zero rounds so the first round can be created', async () => {
    const calls = stub(['contract.read', 'contract.edit'], 'in_review')
    renderAt('/contracts/c1')
    const user = userEvent.setup()
    expect(await screen.findByText('No negotiation rounds yet.')).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'New Round' }))
    await user.type(screen.getByLabelText('Round title'), 'Initial markup')
    await user.click(screen.getByRole('button', { name: 'Create Round' }))
    await waitFor(() =>
      expect(calls).toContainEqual({
        path: '/api/v1/contracts/c1/negotiation-rounds',
        method: 'POST',
        body: { title: 'Initial markup' },
      }),
    )
  })

  it('hides round, redline and custom-field mutations on a frozen (executed) contract', async () => {
    stub(['contract.read', 'contract.edit'], 'executed')
    renderAt('/contracts/c1')
    expect(await screen.findByText('No negotiation rounds yet.')).toBeVisible()
    expect(screen.queryByRole('button', { name: 'New Round' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Propose Redline' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Update Metadata' })).not.toBeInTheDocument()
  })

  it('preloads the rich-text editor with the current version text', async () => {
    stub(['contract.read', 'contract.edit'], 'draft')
    renderAt('/contracts/c1')
    const editor = await screen.findByLabelText('Rich text contract editor')
    await waitFor(() => expect(editor).toHaveTextContent('Agreement body from the current version'))
  })
})

describe('RichContractEditor live co-authoring', () => {
  class FakeSocket {
    static last: FakeSocket
    static OPEN = 1
    readyState = 1
    sent: string[] = []
    onmessage: ((ev: { data: string }) => void) | null = null
    onclose: ((ev: { code: number }) => void) | null = null
    constructor(public url: string) {
      FakeSocket.last = this
    }
    send(data: string) {
      this.sent.push(data)
    }
    close() {}
  }

  beforeEach(() => {
    vi.stubGlobal('WebSocket', FakeSocket)
    setAccessToken('tok')
  })

  async function openEditor() {
    stub(['contract.read', 'contract.edit'], 'draft')
    renderAt('/contracts/c1')
    return screen.findByLabelText('Rich text contract editor')
  }

  it('explains a 4403 close (no edit access) instead of failing silently', async () => {
    await openEditor()
    await waitFor(() => expect(FakeSocket.last).toBeDefined())
    FakeSocket.last.onclose?.({ code: 4403 })
    expect(await screen.findByText(/do not have edit access/)).toBeVisible()
  })

  it('debounces draft_sync instead of sending one frame per keystroke', async () => {
    const editor = await openEditor()
    await waitFor(() => expect(FakeSocket.last).toBeDefined())
    vi.useFakeTimers()
    try {
      for (let i = 0; i < 5; i++) fireEvent.input(editor)
      expect(FakeSocket.last.sent).toHaveLength(0)
      vi.advanceTimersByTime(400)
      expect(FakeSocket.last.sent).toHaveLength(1)
      expect(JSON.parse(String(FakeSocket.last.sent[0]))).toMatchObject({ type: 'draft_sync' })
    } finally {
      vi.useRealTimers()
    }
  })
})
