import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { DashboardPage } from './pages'

vi.mock('../services/auth', () => ({
  useAuth: () => ({
    state: {
      status: 'authenticated',
      me: {
        user: {
          id: 'u1',
          email: 'admin@rooman.test',
          display_name: 'Admin User',
          email_verified: true,
        },
        tenant: { id: 't1', name: 'Rooman Org', slug: 'rooman-org' },
        roles: ['tenant_admin'],
        permissions: [
          'vendor.read',
          'vendor.create',
          'contract.read',
          'contract.create',
          'form.read',
          'form.create',
          'vault.item.read_meta',
          'vault.item.create',
          'user.invite',
          'audit.read',
        ],
        is_platform_admin: false,
      },
    },
    can: (perm: string) =>
      [
        'vendor.read',
        'vendor.create',
        'contract.read',
        'contract.create',
        'form.read',
        'form.create',
        'vault.item.read_meta',
        'vault.item.create',
        'user.invite',
        'audit.read',
      ].includes(perm),
  }),
}))

describe('Workspace Slice 2 DashboardPage', () => {
  beforeEach(() => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input)
        if (url.includes('/api/v1/meta')) {
          return new Response(
            JSON.stringify({ service: 'rooman-trust', version: '1.0.0', environment: 'test' }),
            { status: 200, headers: { 'Content-Type': 'application/json' } },
          )
        }
        if (url.includes('/api/v1/workspace/dashboard')) {
          return new Response(
            JSON.stringify({
              contracts: {
                total: 4,
                active: 2,
                pending_approvals: 1,
                expiring_soon: 1,
                overdue_obligations: 1,
                recent: [{ id: 'c1', title: 'Cloud MSA', status: 'active', end_on: null }],
              },
              forms: { total: 3, published: 2, submissions_total: 12, pending_approvals: 1 },
              vault: {
                total_active: 7,
                expiring_soon: 2,
                rotation_failures: 0,
                security_alerts: 1,
              },
              vendors: {
                total: 5,
                active: 4,
                pending_reviews: 1,
                risk_distribution: { low: 3, medium: 1, high: 1, critical: 0, unrated: 0 },
              },
              documents: {
                total: 6,
                extracted_count: 4,
                recent: [
                  {
                    id: 'd1',
                    filename: 'soc2-report.pdf',
                    source: 'vendor',
                    status: 'clean',
                    url: '/vendors/v1',
                    created_at: '2026-12-12T10:00:00Z',
                  },
                ],
              },
              privacy: { open_dsars: 2, unresolved_findings: 1, upcoming_deadlines: 1 },
              integrations: { active_api_keys: 2, webhooks_total: 1, failed_deliveries: 0 },
              pending_approvals: [
                {
                  kind: 'contract_approval',
                  id: 'ap1',
                  title: 'Contract approval (legal)',
                  url: '/contracts/c1',
                  created_at: '2026-12-12T09:00:00Z',
                },
              ],
              upcoming_deadlines: [
                {
                  kind: 'contract_obligation',
                  id: 'ob1',
                  title: 'Annual SOC2 Evidence',
                  due_on: '2026-12-20',
                  overdue: false,
                  url: '/contracts/c1',
                },
              ],
              activity_timeline: [],
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } },
          )
        }
        if (url.includes('/api/v1/workspace/search')) {
          return new Response(
            JSON.stringify({
              query: 'Cloud',
              category: 'all',
              total: 1,
              items: [
                {
                  category: 'contracts',
                  id: 'c1',
                  title: 'Cloud MSA',
                  subtitle: 'msa',
                  status: 'active',
                  url: '/contracts/c1',
                },
              ],
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } },
          )
        }
        return new Response(JSON.stringify({}), { status: 404 })
      }),
    )
  })

  it('renders cross-module KPIs, quick actions, approvals, deadlines, and global search', async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <DashboardPage />
        </MemoryRouter>
      </QueryClientProvider>,
    )

    expect(await screen.findByText('Contract approval (legal)')).toBeInTheDocument()
    expect(screen.getByText('Annual SOC2 Evidence')).toBeInTheDocument()
    expect(screen.getByText('Create Contract')).toBeInTheDocument()
    expect(screen.getByText('soc2-report.pdf')).toBeInTheDocument()

    const searchBox = screen.getByPlaceholderText(/Search contracts, vendors/i)
    fireEvent.change(searchBox, { target: { value: 'Cloud' } })
    fireEvent.click(screen.getByRole('button', { name: 'Search' }))

    await waitFor(() => {
      expect(screen.getByText(/Showing 1 of 1 results/i)).toBeInTheDocument()
    })
  })
})
