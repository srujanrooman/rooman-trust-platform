import { useQuery } from '@tanstack/react-query'
import { getMeta } from '../services/api'

export function LoginPage() {
  return (
    <div className="mx-auto mt-24 max-w-sm rounded border bg-white p-6">
      <h1 className="mb-2 text-xl font-semibold">Sign in to Rooman Trust</h1>
      <p className="mb-4 text-sm text-slate-600">
        Placeholder. Standalone and Rooman federated sign-in are implemented in Step 13.
      </p>
      <button type="button" disabled className="w-full rounded bg-slate-300 px-4 py-2">
        Sign in (not available yet)
      </button>
    </div>
  )
}

export function DashboardPage() {
  const meta = useQuery({ queryKey: ['meta'], queryFn: getMeta })
  return (
    <section>
      <h1 className="mb-4 text-2xl font-semibold">Dashboard</h1>
      <p className="mb-4 text-slate-600">
        Placeholder. Product dashboards arrive with the modules.
      </p>
      <div className="rounded border bg-white p-4" aria-live="polite">
        <h2 className="font-medium">API connectivity</h2>
        {meta.isPending && <p>Checking…</p>}
        {meta.isError && <p role="alert">API unreachable. Is the backend running?</p>}
        {meta.data && (
          <p>
            {meta.data.service} v{meta.data.version} ({meta.data.environment})
          </p>
        )}
      </div>
    </section>
  )
}

export function ModulePlaceholder({ title }: { title: string }) {
  return (
    <section>
      <h1 className="mb-2 text-2xl font-semibold">{title}</h1>
      <p className="text-slate-600">This module is implemented in a later step.</p>
    </section>
  )
}

export function NotFoundPage() {
  return <h1 className="text-2xl font-semibold">Page not found</h1>
}
