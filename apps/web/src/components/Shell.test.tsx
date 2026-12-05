import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Shell } from './Shell'

vi.mock('../services/auth', () => ({
  useAuth: () => ({
    state: {
      status: 'authenticated',
      me: {
        user: {
          id: 'u1',
          email: 'admin@rooman.test',
          display_name: 'Rooman Admin',
          email_verified: true,
        },
        tenant: { id: 't1', name: 'Rooman Tenant', slug: 'rooman' },
        roles: ['tenant_admin'],
        permissions: ['vendor.read', 'user.read'],
        is_platform_admin: false,
      },
    },
    can: (p: string) => ['vendor.read', 'user.read'].includes(p),
    logout: vi.fn(),
  }),
}))

function mockMobileMatchMedia(matches: boolean) {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: vi.fn().mockImplementation((query: string) => ({
      matches,
      media: query,
      onchange: null,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      addListener: vi.fn(),
      removeListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })),
  })
}

function renderShell(initialPath = '/') {
  return render(
    <MemoryRouter initialEntries={[initialPath]}>
      <Routes>
        <Route path="/" element={<Shell />}>
          <Route index element={<div>Dashboard Content</div>} />
          <Route path="audit" element={<div>Audit Content</div>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  )
}

describe('Shell mobile drawer accessibility', () => {
  afterEach(() => {
    document.body.style.overflow = ''
  })

  it('excludes closed drawer from keyboard nav, traps focus when open, locks body scroll, and restores on Escape/backdrop/unmount', async () => {
    const user = userEvent.setup()
    mockMobileMatchMedia(true)
    document.body.style.overflow = 'auto'

    const { container, unmount } = renderShell('/')
    const drawer = container.querySelector('#primary-navigation') as HTMLElement
    const openBtn = screen.getByRole('button', { name: 'Open navigation' })

    expect(drawer.inert).toBe(true)
    expect(openBtn).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

    openBtn.focus()
    await user.click(openBtn)
    expect(drawer.inert).toBe(false)
    expect(openBtn).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByRole('dialog', { name: 'Primary navigation' })).toHaveAttribute(
      'aria-modal',
      'true',
    )
    expect(screen.getByRole('navigation', { name: 'Primary' })).toBeInTheDocument()
    expect(document.body.style.overflow).toBe('hidden')

    const closeBtn = screen.getByRole('button', { name: 'Close navigation' })
    const signOutBtn = screen.getByRole('button', { name: 'Sign out' })
    expect(closeBtn).toHaveFocus()

    signOutBtn.focus()
    fireEvent.keyDown(window, { key: 'Tab' })
    expect(closeBtn).toHaveFocus()

    fireEvent.keyDown(window, { key: 'Tab', shiftKey: true })
    expect(signOutBtn).toHaveFocus()

    fireEvent.keyDown(window, { key: 'Escape' })
    expect(drawer.inert).toBe(true)
    expect(document.body.style.overflow).toBe('auto')
    expect(openBtn).toHaveFocus()

    await user.click(openBtn)
    expect(document.body.style.overflow).toBe('hidden')
    await user.click(screen.getByTestId('mobile-nav-backdrop'))
    expect(drawer.inert).toBe(true)
    expect(document.body.style.overflow).toBe('auto')
    expect(openBtn).toHaveFocus()

    await user.click(openBtn)
    expect(document.body.style.overflow).toBe('hidden')
    unmount()
    expect(document.body.style.overflow).toBe('auto')
  })
})
