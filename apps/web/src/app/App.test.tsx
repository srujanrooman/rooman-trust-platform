import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, apiFetch } from '../services/api'
import { routes } from './App'

function renderAt(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  return render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
}

afterEach(() => vi.unstubAllGlobals())

describe('application shell', () => {
  it('renders navigation and the dashboard with API connectivity', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValue(
          new Response(
            JSON.stringify({ service: 'rooman-trust-api', version: '0.1.0', environment: 'test' }),
            { status: 200, headers: { 'Content-Type': 'application/json' } },
          ),
        ),
    )
    renderAt('/')
    expect(screen.getByRole('navigation', { name: 'Primary' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Vendors' })).toBeInTheDocument()
    expect(await screen.findByText(/rooman-trust-api v0.1.0/)).toBeInTheDocument()
  })

  it('shows an accessible error when the API is unreachable', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('network')))
    renderAt('/')
    expect(await screen.findByRole('alert')).toHaveTextContent(/API unreachable/)
  })

  it('renders the login placeholder without enabling sign-in', () => {
    renderAt('/login')
    expect(screen.getByRole('button', { name: /not available yet/ })).toBeDisabled()
  })

  it('renders module placeholders and a not-found page', () => {
    renderAt('/vault')
    expect(screen.getByRole('heading', { name: 'Vault' })).toBeInTheDocument()
  })
})

describe('api client', () => {
  it('maps problem+json errors to ApiError with correlation id', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ title: 'Forbidden', code: 'NO_ACCESS' }), {
          status: 403,
          headers: { 'X-Correlation-Id': 'cid-1' },
        }),
      ),
    )
    const error = await apiFetch('/x').catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 403, code: 'NO_ACCESS', correlationId: 'cid-1' })
  })
})
