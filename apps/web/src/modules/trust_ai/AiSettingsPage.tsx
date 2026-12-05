import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { ApiError } from '../../services/api'
import { useAuth } from '../../services/auth'
import { getCurrentTenant, updateTenantAiRoutingPolicy } from './api'
import { TrustAiLayout } from './TrustAiLayout'
import type { AiRoutingPolicy } from './types'

const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

export function AiSettingsPage() {
  const { can } = useAuth()
  const qc = useQueryClient()
  const isTenantAdmin = can('tenant.admin')

  const tenantQuery = useQuery({
    queryKey: ['tenant-current'],
    queryFn: getCurrentTenant,
    enabled: isTenantAdmin,
  })

  const [selectedPolicy, setSelectedPolicy] = useState<AiRoutingPolicy | null>(null)
  const [feedback, setFeedback] = useState<string | null>(null)

  const effectivePolicy: AiRoutingPolicy =
    selectedPolicy ?? tenantQuery.data?.ai_routing_policy ?? 'private_only'

  const updateMut = useMutation({
    mutationFn: (policy: AiRoutingPolicy) => updateTenantAiRoutingPolicy(policy),
    onSuccess: (updated) => {
      setSelectedPolicy(null)
      setFeedback(`Tenant AI routing policy updated to "${updated.ai_routing_policy}".`)
      void qc.invalidateQueries({ queryKey: ['tenant-current'] })
    },
  })

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault()
    setFeedback(null)
    updateMut.mutate(effectivePolicy)
  }

  return (
    <TrustAiLayout title="Trust AI — Routing Settings">
      {!isTenantAdmin ? (
        <p role="alert" className="rounded border bg-white p-4 text-sm text-slate-700">
          You do not have permission (<code>tenant.admin</code>) to view or modify tenant AI routing
          settings.
        </p>
      ) : (
        <div className="space-y-4 rounded border bg-white p-4">
          <div>
            <h2 className="text-lg font-medium">Tenant AI Routing Policy</h2>
            <p className="text-sm text-slate-600">
              Controls whether eligible AI tasks may use an approved zero-data-retention (ZDR) cloud
              provider or must stay strictly in the private runtime. Provider credentials and keys
              are managed at the platform layer and never exposed here.
            </p>
          </div>

          {tenantQuery.isPending && <p className="text-sm text-slate-600">Loading settings…</p>}
          {tenantQuery.isError && (
            <p role="alert" className="text-sm text-red-700">
              {errText(tenantQuery.error)}
            </p>
          )}
          {updateMut.isError && (
            <p
              role="alert"
              className="rounded border border-red-200 bg-red-50 p-3 text-sm text-red-800"
            >
              {errText(updateMut.error)}
            </p>
          )}
          {feedback && (
            <p
              role="status"
              aria-live="polite"
              className="rounded border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-900"
            >
              {feedback}
            </p>
          )}

          {tenantQuery.data && (
            <form onSubmit={handleSubmit} className="space-y-4">
              <div className="text-sm">
                <span className="text-slate-600">Current persisted policy: </span>
                <strong data-testid="current-routing-policy">
                  {tenantQuery.data.ai_routing_policy}
                </strong>
              </div>

              <fieldset className="space-y-2">
                <legend className="text-sm font-medium">Select routing policy</legend>

                <label className="flex items-start gap-2 rounded border p-3 text-sm">
                  <input
                    type="radio"
                    name="ai_routing_policy"
                    value="private_only"
                    checked={effectivePolicy === 'private_only'}
                    onChange={() => setSelectedPolicy('private_only')}
                    className="mt-1"
                  />
                  <span>
                    <strong>private_only</strong> (default)
                    <span className="block text-xs text-slate-600">
                      All AI inference remains within the private VPC/local runtime. Cloud providers
                      are never called for any task.
                    </span>
                  </span>
                </label>

                <label className="flex items-start gap-2 rounded border p-3 text-sm">
                  <input
                    type="radio"
                    name="ai_routing_policy"
                    value="cloud_allowed"
                    checked={effectivePolicy === 'cloud_allowed'}
                    onChange={() => setSelectedPolicy('cloud_allowed')}
                    className="mt-1"
                  />
                  <span>
                    <strong>cloud_allowed</strong>
                    <span className="block text-xs text-slate-600">
                      Permits eligible tasks to use the platform&apos;s ZDR-approved cloud provider
                      after PII/secret redaction. Choosing <code>cloud_allowed</code> does{' '}
                      <strong>not</strong> guarantee cloud routing: <code>restricted</code> data,
                      private-only tasks, and platform-level cloud disables still stay private.
                    </span>
                  </span>
                </label>
              </fieldset>

              <button
                type="submit"
                disabled={updateMut.isPending}
                className="bg-brand rounded px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
              >
                {updateMut.isPending ? 'Saving…' : 'Save routing policy'}
              </button>
            </form>
          )}
        </div>
      )}
    </TrustAiLayout>
  )
}
