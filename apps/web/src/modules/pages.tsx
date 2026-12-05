import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { getMeta } from '../services/api'
import { Alert, Badge, Card } from '../shared/theme'

export function DashboardPage() {
  const meta = useQuery({ queryKey: ['meta'], queryFn: getMeta })

  return (
    <section className="mx-auto max-w-5xl space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-[var(--color-ink)]">Dashboard</h1>
        <p className="mt-1 text-sm text-[var(--color-ink-muted)]">
          Placeholder. Product dashboards arrive with the modules.
        </p>
      </div>

      <Card aria-live="polite">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-base font-semibold text-[var(--color-ink)]">API connectivity</h2>
          {meta.isPending ? <Badge tone="neutral">Checking</Badge> : null}
          {meta.isError ? <Badge tone="danger">Unavailable</Badge> : null}
          {meta.data ? <Badge tone="success">Connected</Badge> : null}
        </div>
        <div className="mt-3 text-sm text-[var(--color-ink-muted)]">
          {meta.isPending ? <p>Checking…</p> : null}
          {meta.isError ? (
            <Alert tone="danger">API unreachable. Is the backend running?</Alert>
          ) : null}
          {meta.data ? (
            <p className="tabular-nums text-[var(--color-ink)]">
              {meta.data.service} v{meta.data.version} ({meta.data.environment})
            </p>
          ) : null}
        </div>
      </Card>
    </section>
  )
}

export function ModulePlaceholder({ title }: { title: string }) {
  return (
    <section className="mx-auto max-w-5xl space-y-4">
      <h1 className="text-2xl font-semibold text-[var(--color-ink)]">{title}</h1>
      <Card>
        <p className="text-sm text-[var(--color-ink-muted)]">
          This module is implemented in a later step.
        </p>
      </Card>
    </section>
  )
}

export function NotFoundPage() {
  return (
    <section className="mx-auto max-w-lg py-12">
      <Card className="space-y-3 text-center">
        <Badge tone="neutral">404</Badge>
        <h1 className="text-2xl font-semibold text-[var(--color-ink)]">Page not found</h1>
        <p className="text-sm text-[var(--color-ink-muted)]">
          The requested page does not exist or has moved.
        </p>
        <div>
          <Link className="text-sm font-medium text-[var(--color-link)] underline" to="/">
            Return to Dashboard
          </Link>
        </div>
      </Card>
    </section>
  )
}
