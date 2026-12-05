import { useState } from 'react'
import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import {
  Alert,
  Badge,
  BrandLogo,
  Breadcrumbs,
  Button,
  Card,
  Input,
  Modal,
  Select,
  Table,
  TableContainer,
  Td,
  Th,
} from './index'

function ModalHarness({ initialOpen = false }: { initialOpen?: boolean }) {
  const [open, setOpen] = useState(initialOpen)
  return (
    <div>
      <button type="button" onClick={() => setOpen(true)}>
        Launch modal
      </button>
      <Modal
        open={open}
        title="Confirm action"
        onClose={() => setOpen(false)}
        footer={
          <button type="button" onClick={() => setOpen(false)}>
            Done
          </button>
        }
      >
        <p>Modal body</p>
      </Modal>
    </div>
  )
}

describe('Rooman Trust shared theme primitives', () => {
  it('renders light and dark BrandLogo variants with accessible alt text', () => {
    const { rerender } = render(<BrandLogo variant="light" />)
    const lightImg = screen.getByRole('img', { name: 'Rooman' })
    expect(lightImg.getAttribute('src')).toContain('logo-rooman-dark')

    rerender(<BrandLogo variant="dark" />)
    const darkImg = screen.getByRole('img', { name: 'Rooman' })
    expect(darkImg.getAttribute('src')).toContain('logo-rooman-light')
  })

  it('renders Alert with role=alert for danger/warning and role=status for info/success', () => {
    render(
      <>
        <Alert tone="danger">Error notice</Alert>
        <Alert tone="info">Status notice</Alert>
      </>,
    )
    expect(screen.getByRole('alert')).toHaveTextContent('Error notice')
    expect(screen.getByRole('status')).toHaveTextContent('Status notice')
  })

  it('handles Button click and disabled behavior', async () => {
    const user = userEvent.setup()
    const onActive = vi.fn()
    const onDisabled = vi.fn()
    render(
      <>
        <Button variant="primary" onClick={onActive}>
          Save
        </Button>
        <Button variant="secondary" disabled onClick={onDisabled}>
          Disabled
        </Button>
      </>,
    )
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await user.click(screen.getByRole('button', { name: 'Disabled' }))
    expect(onActive).toHaveBeenCalledTimes(1)
    expect(onDisabled).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: 'Disabled' })).toBeDisabled()
  })

  it('handles Input and Select typing, selection, labels, and error descriptions', async () => {
    const user = userEvent.setup()
    render(
      <>
        <Input label="Vendor name" hint="Legal entity name" error="Required field" />
        <Select label="Role" defaultValue="employee">
          <option value="employee">Employee</option>
          <option value="tenant_admin">Tenant Admin</option>
        </Select>
      </>,
    )
    const input = screen.getByLabelText('Vendor name')
    expect(input).toHaveAttribute('aria-invalid', 'true')
    const describedBy = input.getAttribute('aria-describedby') ?? ''
    expect(describedBy.split(' ')).toHaveLength(2)
    expect(screen.getByRole('alert')).toHaveTextContent('Required field')
    await user.type(input, 'Acme Corp')
    expect(input).toHaveValue('Acme Corp')

    const select = screen.getByLabelText('Role')
    await user.selectOptions(select, 'tenant_admin')
    expect(select).toHaveValue('tenant_admin')
  })

  it('renders Card, Badge, Table, and Breadcrumbs primitives', () => {
    render(
      <MemoryRouter>
        <Breadcrumbs items={[{ label: 'Rooman Trust', to: '/' }, { label: 'Vendors' }]} />
        <Card>
          <Badge tone="success">Verified</Badge>
          <TableContainer>
            <Table>
              <thead>
                <tr>
                  <Th>Entity</Th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <Td>Acme Corp</Td>
                </tr>
              </tbody>
            </Table>
          </TableContainer>
        </Card>
      </MemoryRouter>,
    )
    expect(screen.getByRole('navigation', { name: 'Breadcrumb' })).toHaveTextContent('Vendors')
    expect(screen.getByRole('table')).toHaveTextContent('Acme Corp')
    expect(screen.getByText('Verified')).toBeInTheDocument()
  })

  it('moves focus into Modal, traps Tab/Shift+Tab, locks body overflow, and restores focus on close', async () => {
    const user = userEvent.setup()
    document.body.style.overflow = 'scroll'
    render(<ModalHarness />)

    const trigger = screen.getByRole('button', { name: 'Launch modal' })
    trigger.focus()
    await user.click(trigger)

    const dialog = screen.getByRole('dialog', { name: 'Confirm action' })
    expect(dialog).toHaveAttribute('aria-modal', 'true')
    expect(document.body.style.overflow).toBe('hidden')

    const closeBtn = screen.getByRole('button', { name: 'Close dialog' })
    const doneBtn = screen.getByRole('button', { name: 'Done' })
    expect(closeBtn).toHaveFocus()

    doneBtn.focus()
    fireEvent.keyDown(window, { key: 'Tab' })
    expect(closeBtn).toHaveFocus()

    fireEvent.keyDown(window, { key: 'Tab', shiftKey: true })
    expect(doneBtn).toHaveFocus()

    fireEvent.keyDown(window, { key: 'Escape' })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(trigger).toHaveFocus()
    expect(document.body.style.overflow).toBe('scroll')
    document.body.style.overflow = ''
  })

  it('closes Modal on backdrop click and restores body overflow on unmount', async () => {
    const user = userEvent.setup()
    document.body.style.overflow = 'auto'
    const { unmount } = render(<ModalHarness initialOpen />)
    expect(document.body.style.overflow).toBe('hidden')

    await user.click(screen.getByTestId('modal-backdrop'))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(document.body.style.overflow).toBe('auto')

    await user.click(screen.getByRole('button', { name: 'Launch modal' }))
    expect(document.body.style.overflow).toBe('hidden')
    unmount()
    expect(document.body.style.overflow).toBe('auto')
    document.body.style.overflow = ''
  })
})
