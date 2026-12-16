import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState, type FormEvent } from 'react'
import { apiFetch, ApiError } from '../../services/api'
import { useAuth } from '../../services/auth'
import { Alert, Button, Card, Input, PageHeader, Select } from '../../shared/theme'

interface TenantCurrent {
  id: string
  name: string
  slug: string
  status: string
  vendor_four_eyes: boolean
  contract_four_eyes: boolean
  contract_approval_threshold: number
  ai_routing_policy: string
}

export function SettingsPage() {
  const { can } = useAuth()
  const qc = useQueryClient()
  const canManage = can('tenant.admin')

  const tenantQ = useQuery({
    queryKey: ['tenant', 'current'],
    queryFn: () => apiFetch<TenantCurrent>('/api/v1/tenants/current'),
  })

  const [vendorFourEyes, setVendorFourEyes] = useState(true)
  const [contractFourEyes, setContractFourEyes] = useState(true)
  const [threshold, setThreshold] = useState('0')
  const [aiRoutingPolicy, setAiRoutingPolicy] = useState('private_only')
  const [savedMsg, setSavedMsg] = useState<string | null>(null)

  useEffect(() => {
    if (tenantQ.data) {
      setVendorFourEyes(tenantQ.data.vendor_four_eyes)
      setContractFourEyes(tenantQ.data.contract_four_eyes)
      setThreshold(String(tenantQ.data.contract_approval_threshold ?? 0))
      setAiRoutingPolicy(
        tenantQ.data.ai_routing_policy === 'cloud_allowed' ? 'cloud_allowed' : 'private_only',
      )
    }
  }, [tenantQ.data])

  const saveMut = useMutation({
    mutationFn: () =>
      apiFetch<TenantCurrent>('/api/v1/tenants/current/settings', {
        method: 'PUT',
        body: JSON.stringify({
          vendor_four_eyes: vendorFourEyes,
          contract_four_eyes: contractFourEyes,
          contract_approval_threshold: Number(threshold) || 0,
          ai_routing_policy: aiRoutingPolicy,
        }),
      }),
    onSuccess: () => {
      setSavedMsg('Tenant governance settings saved.')
      qc.invalidateQueries({ queryKey: ['tenant', 'current'] })
    },
  })

  if (!canManage) {
    return (
      <div className="space-y-4">
        <PageHeader
          eyebrow="Rooman Trust · Settings"
          title="Organization Settings"
          description="Tenant governance and approval controls."
        />
        <Alert tone="warning" title="Admin permission required">
          Only users with <code>tenant.admin</code> can modify organization settings.
        </Alert>
      </div>
    )
  }

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    setSavedMsg(null)
    saveMut.mutate()
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Rooman Trust · Settings"
        title="Organization Settings"
        description="Configure tenant-scoped approval rules and AI routing policy."
      />

      {tenantQ.isLoading && (
        <p className="text-sm text-[var(--color-ink-muted)]">Loading settings…</p>
      )}

      {tenantQ.isError && (
        <Alert tone="danger" title="Unable to load organization settings">
          {tenantQ.error instanceof ApiError ? tenantQ.error.message : 'Request failed.'}
        </Alert>
      )}

      {savedMsg && (
        <Alert tone="success" title="Updated">
          {savedMsg}
        </Alert>
      )}

      {saveMut.isError && (
        <Alert tone="danger" title="Save failed">
          {saveMut.error instanceof ApiError ? saveMut.error.message : 'Failed to update settings.'}
        </Alert>
      )}

      {tenantQ.data && (
        <Card className="max-w-2xl p-6">
          <div className="mb-5 border-b border-[var(--color-border)] pb-4 text-sm">
            <div className="font-semibold text-[var(--color-ink)]">{tenantQ.data.name}</div>
            <div className="text-xs text-[var(--color-ink-muted)]">
              Slug: <code>{tenantQ.data.slug}</code> · Status: <code>{tenantQ.data.status}</code>
            </div>
          </div>

          <form onSubmit={onSubmit} className="space-y-5">
            <label className="flex items-start gap-3 text-sm">
              <input
                type="checkbox"
                checked={vendorFourEyes}
                onChange={(e) => setVendorFourEyes(e.target.checked)}
                className="mt-1"
              />
              <span>
                <span className="block font-medium text-[var(--color-ink)]">
                  Vendor four-eyes approval
                </span>
                <span className="text-xs text-[var(--color-ink-muted)]">
                  Require a different reviewer to approve vendor onboarding than the
                  creator/verifier.
                </span>
              </span>
            </label>

            <label className="flex items-start gap-3 text-sm">
              <input
                type="checkbox"
                checked={contractFourEyes}
                onChange={(e) => setContractFourEyes(e.target.checked)}
                className="mt-1"
              />
              <span>
                <span className="block font-medium text-[var(--color-ink)]">
                  Contract four-eyes approval
                </span>
                <span className="text-xs text-[var(--color-ink-muted)]">
                  Require independent approval before contract execution.
                </span>
              </span>
            </label>

            <Input
              label="Contract approval threshold"
              type="number"
              min={0}
              step="0.01"
              value={threshold}
              onChange={(e) => setThreshold(e.target.value)}
              hint="Contracts above this monetary value require formal approval."
            />

            <Select
              label="Trust AI routing policy"
              value={aiRoutingPolicy}
              onChange={(e) => setAiRoutingPolicy(e.target.value)}
            >
              <option value="private_only">Private only (Rooman Ollama, no cloud)</option>
              <option value="cloud_allowed">Cloud allowed (after PII/secret redaction)</option>
            </Select>

            <div className="pt-2">
              <Button type="submit" disabled={saveMut.isPending}>
                {saveMut.isPending ? 'Saving…' : 'Save settings'}
              </Button>
            </div>
          </form>
        </Card>
      )}
    </div>
  )
}
