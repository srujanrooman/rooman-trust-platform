import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { SecurityDashboardPage } from './SecurityDashboardPage'

vi.mock('../../services/auth', () => ({
  useAuth: () => ({
    state: { status: 'authenticated' },
    can: () => true,
  }),
}))

describe('Vault Slice 4 SecurityDashboardPage', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
  })

  it('renders security KPIs, trends, alerts, timeline, exports, and SIEM controls', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = typeof input === 'string' ? input : input.toString()
      if (url.includes('/api/v1/security-audit/dashboard')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              summary: {
                total_events_7d: 14,
                critical_high_count: 2,
                failed_auth_7d: 1,
                policy_violations_7d: 1,
                rotation_failures: 0,
                weak_or_breached_items: 1,
              },
              audit_trends: [{ date: '2026-12-12', total: 14, failed_auth: 1 }],
              critical_high_alerts: [
                {
                  id: 'ev-1',
                  occurred_at: '2026-12-12T10:00:00Z',
                  actor_id: 'u1',
                  actor_kind: 'human',
                  category: 'directory',
                  action: 'directory.sync.failed',
                  severity: 'high',
                  resource_kind: 'directory_connection',
                  resource_id: 'd1',
                  outcome: 'failed',
                  ip_address: null,
                  correlation_id: 'cid-1',
                  metadata: {},
                  prev_hash: null,
                  event_hash: 'abc',
                },
              ],
              recent_events: [],
              directory_health: { connections: 1, healthy: 1, failed: 0 },
              notifications: { sent: 3, failed: 0 },
              siem: { active_subscriptions: 1, delivered: 5, failed: 0 },
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } },
          ),
        )
      }
      if (url.includes('/api/v1/security-audit/events')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              total: 1,
              items: [
                {
                  id: 'ev-1',
                  occurred_at: '2026-12-12T10:00:00Z',
                  actor_id: 'u1',
                  actor_kind: 'human',
                  category: 'directory',
                  action: 'directory.sync.failed',
                  severity: 'high',
                  resource_kind: 'directory_connection',
                  resource_id: 'd1',
                  outcome: 'failed',
                  ip_address: null,
                  correlation_id: 'cid-1',
                  metadata: {},
                  prev_hash: null,
                  event_hash: 'abc',
                },
              ],
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } },
          ),
        )
      }
      if (url.includes('/api/v1/security-audit/siem/subscriptions')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: [
                {
                  id: 'sub-1',
                  name: 'Rooman SOC',
                  url: 'https://siem.rooman.internal/ingest',
                  format: 'cef',
                  event_categories: [],
                  min_severity: 'medium',
                  retention_days: 90,
                  active: true,
                  created_at: '2026-12-12T00:00:00Z',
                },
              ],
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } },
          ),
        )
      }
      return Promise.resolve(new Response(JSON.stringify({ items: [] }), { status: 200 }))
    })

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <SecurityDashboardPage />
        </MemoryRouter>
      </QueryClientProvider>,
    )

    expect(await screen.findByText('14')).toBeTruthy()
    expect(await screen.findAllByText('directory.sync.failed')).toHaveLength(2)
    expect(await screen.findByText('Rooman SOC')).toBeTruthy()
    expect(screen.getByText('Rooman Mail Security Alerts')).toBeTruthy()
  })
})
