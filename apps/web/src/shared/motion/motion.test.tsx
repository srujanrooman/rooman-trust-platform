import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import { GovernanceSceneCanvas } from './GovernanceSceneCanvas'
import { RevealSection, SmoothScrollProvider, StaggerGrid } from './index'

describe('Rooman Motion & 3D primitives', () => {
  it('renders static SVG fallback when WebGL is unavailable', () => {
    const { container } = render(
      <GovernanceSceneCanvas variant="governance" className="h-40 w-40" />,
    )
    expect(container.querySelector('[data-webgl-fallback="true"]')).toBeInTheDocument()
  })

  it('respects prefers-reduced-motion and unmounts SmoothScrollProvider cleanly', () => {
    const origMatchMedia = window.matchMedia
    window.matchMedia = vi.fn().mockImplementation((query: string) => ({
      matches: query.includes('prefers-reduced-motion'),
      media: query,
      onchange: null,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    }))
    try {
      const { unmount } = render(
        <MemoryRouter>
          <SmoothScrollProvider>
            <RevealSection>
              <div>Section Content</div>
            </RevealSection>
            <StaggerGrid>
              <div>KPI 1</div>
              <div>KPI 2</div>
            </StaggerGrid>
          </SmoothScrollProvider>
        </MemoryRouter>,
      )
      expect(screen.getByText('Section Content')).toBeInTheDocument()
      expect(screen.getByText('KPI 1')).toBeInTheDocument()
      unmount()
    } finally {
      window.matchMedia = origMatchMedia
    }
  })
})
