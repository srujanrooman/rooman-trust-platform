import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { routes } from '../../app/App'
import { setAccessToken } from '../../services/api'
import { AuthProvider } from '../../services/auth'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const tenant = (policy: string) => ({
  id: 't1',
  name: 'Acme',
  slug: 'acme',
  status: 'active',
  vendor_four_eyes: true,
  contract_four_eyes: true,
  contract_approval_threshold: 0,
  ai_routing_policy: policy,
})

function setup(policy: string) {
  const puts: unknown[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const path = new URL(String(input)).pathname
      if (path === '/api/v1/auth/refresh')
        return Promise.resolve(
          json({ access_token: 't', expires_in: 900, tenant_id: 't1', organizations: [] }),
        )
      if (path === '/api/v1/auth/me')
        return Promise.resolve(
          json({
            user: { id: 'u', email: 'x@y.test', display_name: 'X', email_verified: true },
            tenant: { id: 't1', name: 'Acme', slug: 'acme' },
            roles: ['tenant_admin'],
            permissions: ['tenant.admin'],
            is_platform_admin: false,
          }),
        )
      if (path === '/api/v1/tenants/current/settings' && init?.method === 'PUT') {
        puts.push(JSON.parse(String(init.body)))
        return Promise.resolve(json(tenant('cloud_allowed')))
      }
      if (path === '/api/v1/tenants/current') return Promise.resolve(json(tenant(policy)))
      return Promise.resolve(json({ title: 'nf' }, 404))
    }),
  )
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <AuthProvider>
        <RouterProvider router={createMemoryRouter(routes, { initialEntries: ['/settings'] })} />
      </AuthProvider>
    </QueryClientProvider>,
  )
  return puts
}

beforeEach(() => setAccessToken(null))
afterEach(() => vi.unstubAllGlobals())

describe('SettingsPage AI routing policy', () => {
  it('only offers the values the backend accepts', async () => {
    setup('private_only')
    const select = await screen.findByLabelText('Trust AI routing policy')
    const values = Array.from(select.querySelectorAll('option')).map((o) => o.getAttribute('value'))
    expect(values).toEqual(['private_only', 'cloud_allowed'])
  })

  it('shows a legacy stored value as private_only and saves cloud_allowed', async () => {
    const puts = setup('local_only')
    const user = userEvent.setup()
    const select = (await screen.findByLabelText('Trust AI routing policy')) as HTMLSelectElement
    await waitFor(() => expect(select.value).toBe('private_only'))
    await user.selectOptions(select, 'cloud_allowed')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    await waitFor(() => expect(puts).toHaveLength(1))
    expect(puts[0]).toMatchObject({ ai_routing_policy: 'cloud_allowed' })
  })
})
