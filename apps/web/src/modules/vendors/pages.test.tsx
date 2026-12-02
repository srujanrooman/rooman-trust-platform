import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { routes } from '../../app/App'
import { setAccessToken } from '../../services/api'
import { AuthProvider } from '../../services/auth'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const SESSION = { access_token: 't', expires_in: 900, tenant_id: 't1', organizations: [] }
const me = (permissions: string[]) => ({
  user: { id: 'u', email: 'x@y.test', display_name: 'X', email_verified: true },
  tenant: { id: 't1', name: 'Acme', slug: 'acme' },
  roles: [],
  permissions,
  is_platform_admin: false,
})
const VENDOR = {
  id: 'v1',
  legal_name: 'Globex Ltd',
  category: null,
  country: 'IN',
  status: 'onboarding',
  status_reason: 'Bank letter is unreadable',
  tax_id_last4: null,
  contact: { name: 'V', email: 'v@g.test' },
  checklist: [
    {
      requirement_key: 'bank_proof',
      label: 'Bank proof',
      mandatory: true,
      status: 'pending',
      document_id: null,
      expires_on: null,
      note: null,
    },
  ],
}

function stub(permissions: string[], extra: Record<string, () => Response> = {}) {
  vi.stubGlobal(
    'fetch',
    vi.fn((input: RequestInfo | URL) => {
      const path = new URL(String(input)).pathname
      const h: Record<string, () => Response> = {
        '/api/v1/auth/refresh': () => json(SESSION),
        '/api/v1/auth/me': () => json(me(permissions)),
        '/api/v1/vendors': () => json({ items: [VENDOR] }),
        '/api/v1/vendors/v1': () => json(VENDOR),
        '/api/v1/vendors/v1/documents': () => json({ items: [] }),
        '/api/v1/vendors/v1/gaps': () =>
          json({
            missing_documents: ['bank_proof'],
            expired_documents: [],
            expiring_soon: [],
            missing_profile_fields: ['tax_id'],
          }),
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

describe('vendor pages', () => {
  it('lists vendors and shows the create form only with vendor.manage', async () => {
    stub(['vendor.read', 'vendor.manage'], {
      '/api/v1/vendors/dashboard': () => json({ by_status: { draft: 1 }, awaiting_review: 0 }),
    })
    renderAt('/vendors')
    expect(await screen.findByRole('link', { name: 'Globex Ltd' })).toBeVisible()
    expect(screen.getByRole('button', { name: 'Create vendor' })).toBeVisible()
  })

  it('hides the create form without vendor.manage', async () => {
    stub(['vendor.read', 'vendor.verify'], {
      '/api/v1/vendors/dashboard': () => json({ by_status: {}, awaiting_review: 0 }),
    })
    renderAt('/vendors')
    expect(await screen.findByRole('link', { name: 'Globex Ltd' })).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Create vendor' })).not.toBeInTheDocument()
  })

  it('vendor user lands on their own onboarding with missing items and no internal actions', async () => {
    stub(['vendor.read', 'vendor.document.upload', 'vendor.submit', 'vendor.profile.update'])
    renderAt('/vendors')
    expect(await screen.findByRole('heading', { name: 'Globex Ltd' })).toBeVisible()
    expect(screen.getByText(/Bank letter is unreadable/)).toBeVisible()
    expect(screen.getByText(/Document: bank proof/)).toBeVisible()
    expect(screen.getByRole('button', { name: 'Submit for review' })).toBeVisible()
    for (const name of ['Approve', 'Reject', 'Start review', 'Run risk assessment']) {
      expect(screen.queryByRole('button', { name })).not.toBeInTheDocument()
    }
  })

  it('reviewer sees approval actions per permission and the advisory AI label', async () => {
    stub(['vendor.read', 'vendor.verify', 'ai.job.read', 'ai.result.review'], {
      '/api/v1/vendors/v1/ai-suggestions': () => json({ items: [] }),
    })
    renderAt('/vendors/v1')
    expect(await screen.findByText(/not a language model/)).toBeVisible()
    expect(screen.getByRole('button', { name: 'Reject' })).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument()
  })
})
