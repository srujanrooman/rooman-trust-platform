import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi, beforeEach } from 'vitest'
import { SecuritySettingsPage } from './SecuritySettingsPage'

describe('Vault Slice 1 SecuritySettingsPage', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
  })

  it('renders TOTP status, WebAuthn keys, and active sessions', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = typeof input === 'string' ? input : input.toString()
      if (url.includes('/api/v1/auth/mfa/status')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              totp_enabled: true,
              totp_verified: true,
              recovery_codes_remaining: 8,
              step_up_valid: true,
              webauthn_credentials: [
                {
                  id: 'w1',
                  credential_id: 'cred-1',
                  label: 'YubiKey 5C',
                  alg: 'ES256',
                  sign_count: 3,
                  transports: ['usb'],
                  created_at: '2026-12-12T00:00:00Z',
                  last_used_at: null,
                },
              ],
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } },
          ),
        )
      }
      if (url.includes('/api/v1/auth/sessions')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: [
                {
                  id: 's1',
                  tenant_id: 't1',
                  auth_method: 'password',
                  is_current: true,
                  created_at: '2026-12-12T00:00:00Z',
                  last_used_at: '2026-12-12T01:00:00Z',
                  idle_expires_at: '2026-12-12T12:00:00Z',
                  revoked_at: null,
                  revoked_reason: null,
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
          <SecuritySettingsPage />
        </MemoryRouter>
      </QueryClientProvider>,
    )

    expect(await screen.findByText('YubiKey 5C')).toBeInTheDocument()
    expect(screen.getByText(/Recovery codes remaining:/)).toBeInTheDocument()
    expect(screen.getByText('Current')).toBeInTheDocument()
  })
})
