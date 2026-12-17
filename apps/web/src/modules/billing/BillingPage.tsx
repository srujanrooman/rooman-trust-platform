/** Billing & Subscription Management Page (B-01). */

import { useQuery } from '@tanstack/react-query'
import { apiFetch } from '../../services/api'
import {
  Badge,
  Card,
  PageHeader,
  StatCard,
  Table,
  TableContainer,
  Td,
  Th,
} from '../../shared/theme'

interface Plan {
  id: string
  name: string
  code: string
  price_monthly_cents: number
  currency: string
}

interface Subscription {
  id: string
  plan_id: string
  status: string
  current_period_end: string | null
}

interface Invoice {
  id: string
  invoice_number: string
  amount_cents: number
  currency: string
  status: string
  issued_at: string | null
}

export function BillingPage() {
  const plansQuery = useQuery({
    queryKey: ['billing-plans'],
    queryFn: () => apiFetch<{ items: Plan[] }>('/api/v1/billing/plans'),
  })
  const subsQuery = useQuery({
    queryKey: ['billing-subscriptions'],
    queryFn: () => apiFetch<{ items: Subscription[] }>('/api/v1/billing/subscriptions'),
  })
  const invoicesQuery = useQuery({
    queryKey: ['billing-invoices'],
    queryFn: () => apiFetch<{ items: Invoice[] }>('/api/v1/billing/invoices'),
  })

  const plans = plansQuery.data?.items ?? []
  const subs = subsQuery.data?.items ?? []
  const invoices = invoicesQuery.data?.items ?? []

  return (
    <div>
      <PageHeader
        title="Billing & Subscriptions"
        description="Manage your Rooman Trust plan, active subscriptions, and invoice history."
      />

      <div className="mb-4 grid grid-cols-1 gap-4 sm:grid-cols-3">
        <StatCard label="Available Plans" value={plans.length} accent="blue" />
        <StatCard label="Active Subscriptions" value={subs.length} accent="success" />
        <StatCard label="Invoices" value={invoices.length} accent="brand" />
      </div>

      <Card padded className="mb-4">
        <h2 className="mb-3 text-sm font-semibold">Plans</h2>
        <TableContainer>
          <Table>
            <thead>
              <tr>
                <Th>Name</Th>
                <Th>Code</Th>
                <Th>Monthly Price</Th>
              </tr>
            </thead>
            <tbody>
              {plans.length === 0 ? (
                <tr>
                  <Td colSpan={3} className="text-center text-sm opacity-70">
                    No billing plans configured yet.
                  </Td>
                </tr>
              ) : (
                plans.map((pl) => (
                  <tr key={pl.id}>
                    <Td className="font-medium">{pl.name}</Td>
                    <Td>{pl.code}</Td>
                    <Td>
                      {(pl.price_monthly_cents / 100).toFixed(2)} {pl.currency}
                    </Td>
                  </tr>
                ))
              )}
            </tbody>
          </Table>
        </TableContainer>
      </Card>

      <Card padded>
        <h2 className="mb-3 text-sm font-semibold">Invoices</h2>
        <TableContainer>
          <Table>
            <thead>
              <tr>
                <Th>Invoice #</Th>
                <Th>Amount</Th>
                <Th>Status</Th>
                <Th>Issued</Th>
              </tr>
            </thead>
            <tbody>
              {invoices.length === 0 ? (
                <tr>
                  <Td colSpan={4} className="text-center text-sm opacity-70">
                    No invoices generated yet.
                  </Td>
                </tr>
              ) : (
                invoices.map((inv) => (
                  <tr key={inv.id}>
                    <Td className="font-medium">{inv.invoice_number}</Td>
                    <Td>
                      {(inv.amount_cents / 100).toFixed(2)} {inv.currency}
                    </Td>
                    <Td>
                      <Badge tone={inv.status === 'paid' ? 'success' : 'warning'}>
                        {inv.status}
                      </Badge>
                    </Td>
                    <Td>{inv.issued_at ? new Date(inv.issued_at).toLocaleDateString() : '—'}</Td>
                  </tr>
                ))
              )}
            </tbody>
          </Table>
        </TableContainer>
      </Card>
    </div>
  )
}
