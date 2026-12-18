import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { Pagination } from './Pagination'

describe('Pagination', () => {
  it('shows the visible range and disables Previous on the first page', () => {
    render(<Pagination offset={0} limit={25} total={60} onChange={() => {}} />)
    expect(screen.getByText('Showing 1–25 of 60')).toBeVisible()
    expect(screen.getByRole('button', { name: 'Previous' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Next' })).toBeEnabled()
  })

  it('moves by one page in either direction', async () => {
    const onChange = vi.fn()
    render(<Pagination offset={25} limit={25} total={60} onChange={onChange} />)
    await userEvent.click(screen.getByRole('button', { name: 'Next' }))
    expect(onChange).toHaveBeenLastCalledWith(50)
    await userEvent.click(screen.getByRole('button', { name: 'Previous' }))
    expect(onChange).toHaveBeenLastCalledWith(0)
  })

  it('clamps the range and disables Next on the last page', () => {
    render(<Pagination offset={50} limit={25} total={60} onChange={() => {}} />)
    expect(screen.getByText('Showing 51–60 of 60')).toBeVisible()
    expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled()
  })

  it('renders nothing when there are no rows', () => {
    const { container } = render(<Pagination offset={0} limit={25} total={0} onChange={() => {}} />)
    expect(container).toBeEmptyDOMElement()
  })
})
