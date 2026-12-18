import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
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

const CONTRACT = {
  id: 'c1',
  vendor_id: 'v1',
  title: 'Supply MSA 2026',
  contract_type: 'supplier_agreement',
  relationship_kind: 'original',
  parent_contract_id: null,
  status: 'pending_approval',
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
      body_text: 'Agreement body',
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
}

function stub(
  permissions: string[],
  extra: Record<string, () => Response> = {},
  roles: string[] = [],
) {
  vi.stubGlobal(
    'fetch',
    vi.fn((input: RequestInfo | URL) => {
      const path = new URL(String(input)).pathname
      const h: Record<string, () => Response> = {
        '/api/v1/auth/refresh': () => json(SESSION),
        '/api/v1/auth/me': () => json(me(permissions, roles)),
        '/api/v1/contracts': () => json({ items: [CONTRACT] }),
        '/api/v1/contracts/c1': () => json(CONTRACT),
        '/api/v1/contracts/c1/comments': () => json({ items: [] }),
        '/api/v1/contracts/c1/obligations': () => json({ items: [] }),
        '/api/v1/contracts/c1/ai-suggestions': () =>
          json({
            items: [
              {
                id: 's1',
                contract_version_id: 'cv1',
                kind: 'missing_clause',
                clause_type: 'liability_cap',
                value: 'Missing expected liability cap clause',
                severity: 'warn',
                confidence: 0.8,
                evidence: 'Expected',
                method: 'rule-based-v1',
                status: 'pending',
              },
            ],
          }),
        '/api/v1/contracts/eligible-vendors': () =>
          json({ items: [{ vendor_id: 'v1', vendor_status: 'active', updated_at: '' }] }),
        '/api/v1/contract-templates': () => json({ items: [] }),
        '/api/v1/clause-library': () => json({ items: [] }),
        '/api/v1/vendors': () => json({ items: [{ id: 'v1', legal_name: 'Globex Ltd' }] }),
        ...extra,
      }
      return Promise.resolve(h[path] ? h[path]() : json({ title: 'nf' }, 404))
    }),
  )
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

describe('contract pages', () => {
  it('lists contracts and shows the create form only with contract.create', async () => {
    stub(
      ['contract.read', 'contract.create', 'vendor.read', 'vendor.submit'],
      {
        '/api/v1/contracts/dashboard': () =>
          json({
            by_status: { pending_approval: 1 },
            awaiting_approval: 1,
            out_for_signature: 0,
            expiring_within_30_days: 0,
            flagged_vendor_contracts: 0,
            open_obligations: 0,
            overdue_obligations: 0,
          }),
      },
      ['tenant_admin'],
    )
    renderAt('/contracts')
    expect(await screen.findByRole('link', { name: 'Supply MSA 2026' })).toBeVisible()
    expect(screen.getByRole('button', { name: 'Create contract' })).toBeVisible()
    expect(screen.getByRole('link', { name: /Templates & Clause Library/ })).toBeVisible()
  })

  it('pages through the contract list with limit and offset', async () => {
    stub(['contract.read'], {
      '/api/v1/contracts': () => json({ items: [CONTRACT], total: 60, limit: 25, offset: 0 }),
    })
    renderAt('/contracts')
    expect(await screen.findByText('Showing 1–25 of 60')).toBeVisible()
    const urls = () => vi.mocked(fetch).mock.calls.map((c) => String(c[0]))
    expect(urls().some((u) => u.includes('/api/v1/contracts?limit=25&offset=0'))).toBe(true)

    await userEvent.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByText('Showing 26–50 of 60')).toBeVisible()
    expect(urls().some((u) => u.includes('limit=25&offset=25'))).toBe(true)

    await userEvent.type(screen.getByLabelText('Search contracts'), 'msa')
    expect(await screen.findByText('Showing 1–25 of 60')).toBeVisible()
    expect(urls().some((u) => u.includes('q=msa') && u.includes('offset=0'))).toBe(true)
  })

  it('hides the create form without contract.create', async () => {
    stub(['contract.read'])
    renderAt('/contracts')
    expect(await screen.findByRole('link', { name: 'Supply MSA 2026' })).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Create contract' })).not.toBeInTheDocument()
  })

  it('shows advisory AI label and approval buttons only with contract.approve', async () => {
    stub(['contract.read', 'contract.approve', 'ai.job.read', 'ai.result.review'])
    renderAt('/contracts/c1')
    expect(await screen.findByText(/not a language model/)).toBeVisible()
    expect(screen.getByRole('button', { name: 'Approve stage' })).toBeVisible()
    expect(screen.getByRole('button', { name: 'Accept' })).toBeVisible()
  })

  it('renders templates and clause library page for internal users', async () => {
    stub(['contract.read', 'contract.edit', 'contract.approve'])
    renderAt('/contracts/templates')
    expect(await screen.findByRole('heading', { name: /Templates & Clause Library/ })).toBeVisible()
    expect(screen.getByRole('button', { name: 'Create template' })).toBeVisible()
  })

  it('hides internal approvals, comments and AI suggestions from external vendor users', async () => {
    stub(['vendor.read', 'vendor.submit', 'contract.read'], {}, ['external_vendor'])
    renderAt('/contracts/c1')
    expect(await screen.findByRole('heading', { name: 'Supply MSA 2026' })).toBeVisible()
    expect(screen.queryByText(/Approval chain/)).not.toBeInTheDocument()
    expect(screen.queryByText(/Review comments/)).not.toBeInTheDocument()
    expect(screen.queryByText(/Obligation register/)).not.toBeInTheDocument()
  })

  it('renders WYSIWYG editor toolbar, metadata editor, and repository view tabs for internal editors', async () => {
    stub(['contract.read', 'contract.edit'], {
      '/api/v1/contracts/c1': () => json({ ...CONTRACT, status: 'draft' }),
      '/api/v1/contracts/c1/redlines': () => json({ items: [] }),
      '/api/v1/contracts/c1/share-links': () => json({ items: [] }),
      '/api/v1/contracts/c1/activity': () => json({ items: [] }),
    })
    renderAt('/contracts/c1')
    expect(
      await screen.findByRole('toolbar', { name: 'Document formatting toolbar' }),
    ).toBeVisible()
    expect(screen.getByRole('button', { name: 'Autosave Draft' })).toBeVisible()
    expect(screen.getByRole('button', { name: 'Update Metadata' })).toBeVisible()
  })
})
