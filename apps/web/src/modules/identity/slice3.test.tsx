import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { EnterpriseIdentityPage } from './EnterpriseIdentityPage'

vi.mock('../../services/auth', () => ({
  useAuth: () => ({
    state: { status: 'authenticated' },
    can: () => true,
  }),
}))

describe('Vault Slice 3 EnterpriseIdentityPage', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
  })

  it('renders SCIM tokens, provisioned users, directory connections, and Vault groups', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = typeof input === 'string' ? input : input.toString()
      if (url.includes('/api/v1/enterprise-identity/scim-tokens')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: [
                {
                  id: 'tok-1',
                  name: 'Okta SCIM Prod',
                  token_prefix: 'scim_abcd123',
                  scopes: ['scim.read', 'scim.write'],
                  created_by: 'u1',
                  expires_at: null,
                  last_used_at: null,
                  revoked_at: null,
                  created_at: '2026-12-12T00:00:00Z',
                },
              ],
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } },
          ),
        )
      }
      if (url.includes('/api/v1/enterprise-identity/provisioned-users')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: [
                {
                  id: 'u-scim-1',
                  external_id: 'ext-1',
                  user_name: 'alice@corp.test',
                  display_name: 'Alice Corp',
                  active: true,
                  membership_status: 'active',
                  updated_at: '2026-12-12T00:00:00Z',
                },
              ],
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } },
          ),
        )
      }
      if (url.includes('/api/v1/enterprise-identity/directories')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: [
                {
                  id: 'dir-1',
                  name: 'Corporate LDAPS',
                  provider_type: 'ldap',
                  host: 'ldaps.corp.local',
                  port: 636,
                  use_tls: true,
                  verify_tls_cert: true,
                  has_ca_cert: false,
                  bind_dn: 'cn=svc,dc=corp,dc=local',
                  base_dn: 'dc=corp,dc=local',
                  user_filter: '(objectClass=person)',
                  group_filter: '(objectClass=groupOfNames)',
                  group_role_mapping: {},
                  conflict_resolution: 'directory_wins',
                  sync_interval_minutes: 60,
                  enabled: true,
                  last_sync_at: null,
                  last_sync_status: 'succeeded',
                  key_ref: 'local-v1',
                  created_at: '2026-12-12T00:00:00Z',
                  updated_at: '2026-12-12T00:00:00Z',
                },
              ],
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } },
          ),
        )
      }
      if (url.includes('/api/v1/enterprise-identity/groups')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: [
                {
                  id: 'grp-1',
                  name: 'SecOps Vault Group',
                  description: 'Security team',
                  external_id: null,
                  source: 'local',
                  role_keys: ['auditor'],
                  policy: {},
                  members: [],
                  shares: [],
                  created_at: '2026-12-12T00:00:00Z',
                  updated_at: '2026-12-12T00:00:00Z',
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
          <EnterpriseIdentityPage />
        </MemoryRouter>
      </QueryClientProvider>,
    )

    expect(await screen.findByText(/Okta SCIM Prod/)).toBeTruthy()
    expect(await screen.findByText('alice@corp.test')).toBeTruthy()
    expect(await screen.findByText('Corporate LDAPS')).toBeTruthy()
    expect(await screen.findByText('SecOps Vault Group')).toBeTruthy()
  })
})
