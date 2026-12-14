import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { VaultHealthPage } from './VaultHealthPage'

vi.mock('../../services/auth', () => ({
  useAuth: () => ({
    state: { status: 'authenticated' },
    can: () => true,
  }),
}))

describe('Vault Slice 2 VaultHealthPage', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
  })

  it('renders health score, findings, recommendations, generator, and policies', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = typeof input === 'string' ? input : input.toString()
      if (url.includes('/api/v1/vault/health')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              total_active: 3,
              health_score: 72,
              weak_count: 1,
              reused_count: 2,
              breached_count: 0,
              rotation_due_count: 1,
              old_unchanged_count: 0,
              findings: [
                {
                  item_id: 'item-1',
                  name: 'Legacy API Key',
                  kind: 'api_key',
                  issues: ['weak', 'rotation_due'],
                  strength_score: 1,
                  rotation_due_at: '2026-12-01T00:00:00Z',
                  updated_at: '2026-12-10T00:00:00Z',
                },
              ],
              recommendations: ['Rotate 1 weak credential(s) immediately.'],
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } },
          ),
        )
      }
      if (url.includes('/api/v1/vault/policies')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: [
                {
                  id: 'pol-1',
                  name: 'Default Enterprise Policy',
                  min_length: 14,
                  require_upper: true,
                  require_lower: true,
                  require_digit: true,
                  require_symbol: true,
                  max_age_days: 90,
                  disallow_reuse: true,
                  is_default: true,
                  created_at: '2026-12-12T00:00:00Z',
                },
              ],
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } },
          ),
        )
      }
      return Promise.resolve(new Response('{}', { status: 200 }))
    })

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <VaultHealthPage />
        </MemoryRouter>
      </QueryClientProvider>,
    )

    expect(await screen.findByText('72%')).toBeTruthy()
    expect(await screen.findByText('Legacy API Key')).toBeTruthy()
    expect(await screen.findByText('Default Enterprise Policy')).toBeTruthy()
    expect(screen.getByText('Secure Password Generator')).toBeTruthy()
  })
})
