/** Tenant settings page. */

import { useMutation, useQuery, useQueryClient, useState } from 'react'
import { apiFetch, ApiError } from '../../services/api'
import { useAuth } from '../../services/auth'
import { Alert, Badge, Button, Card, Input, StatCard } from '../../shared/theme'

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

interface SettingsUpdate {
  vendor_four_eyes?: boolean
  contract_four_eyes?: boolean
  contract_approval_threshold?: number
  ai_routing_policy?: string
}

export function SettingsPage() {
  const { can } = useAuth()
  const qc = useQueryClient()
  const isAdmin = can('tenant.admin')

  const [feedback, setFeedback] = useState<string | null>(null)
  const [feedbackTone, setFeedbackTone] = useState<'success' | 'danger'>('success')
  const [saving, setSaving] = useState(false)

  const query = useQuery({
    queryKey: ['tenant-current'],
    queryFn: () => apiFetch<TenantCurrent>('/api/v1/tenants/current'),
    enabled: isAdmin,
  })

  const tenant: TenantCurrent | null = query.data ?? null
  const isLoading = query.isFetching
  const isError = query.isError
  const error = query.error as ApiError | null

  const saveMut = useMutation({
    mutationFn: async (updates: SettingsUpdate) => {
      const res = await apiFetch<{ ok: true }>('/api/v1/tenants/current/settings', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(updates),
      })
      return res
    },
    onSuccess: () => {
      setSaving(false)
      setFeedback('Settings saved.')
      setFeedbackTone('success')
      void qc.invalidateQueries({ queryKey: ['tenant-current'] })
    },
    onError: (err: unknown) => {
      setSaving(false)
      setFeedback(err instanceof ApiError ? err.message : 'Save failed.')
      setFeedbackTone('danger')
    },
  })

  const handleSave = (e: React.FormEvent) => {
    e.preventDefault()
    if (!tenant) return
    setSaving(true)
    saveMut.mutate({
      vendor_four_eyes: tenant.vendor_four_eyes,
      contract_four_eyes: tenant.contract_four_eyes,
      contract_approval_threshold: tenant.contract_approval_threshold,
      ai_routing_policy: tenant.ai_routing_policy,
    })
  }

  if (!isAdmin) {
    return (
      <Card padded>
        <Alert tone="danger">
          You do not have permission to view tenant settings ({'tenant.admin'} required).
        </Alert>
      </Card>
    )
  }

  if (isError) {
    return (
      <Card padded>
        <Alert tone="danger">
          {error instanceof ApiError ? error.message : 'Failed to load settings.'}
        </Alert>
      </Card>
    )
  }

  if (!tenant || isLoading) {
    return (
      <Card padded>
        <p className="text-xs text-[var(--color-ink-muted)]">Loading settings…</p>
      </Card>
    )
  }

  const toggle = (key: 'vendor_four_eyes' | 'contract_four_eyes') => {
    if (!tenant) return
    const next: SettingsUpdate = { [key]: !tenant[key] }
    saveMut.mutate(next)
    setFeedback(`Updating ${key.replace(/_/g, ' ')}…`)
    setFeedbackTone('success')
  }

  return (
    <div className="space-y-4">
      <Card padded>
        <h2 className="text-sm font-semibold text-[var(--color-ink)]">Tenant Settings</h2>
        <p className="text-xs text-[var(--color-ink-muted)]">
          Configure tenant-level behavior. Requires {@link
            to="/admin"
            className="text-[#2563eb] hover:underline"
          }>platform admin</link> privileges.
        </p>
      </Card>

      {feedback && (
        <Alert tone={feedbackTone} className="mb-3">
          {feedback}
        </Alert>
      )}

      <Card padded>
        <h3 className="text-xs font-semibold text-[var(--color-ink-muted)] mb-4">Approval &amp; Workflow</h3>
        <div className="space-y-3">
          <div className="flex items-center justify-between">
            <div>
              <span className="text-sm text-[var(--color-ink)]">Vendor four-eyes approval</span>
              <p className="text-xs text-[var(--color-ink-muted)]">
                Requires a second approver for vendor onboarding.
              </p>
            </div>
            <Badge tone={tenant.vendor_four_eyes ? 'success' : 'neutral'}>
              {tenant.vendor_four_eyes ? 'On' : 'Off'}
            </Badge>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => toggle('vendor_four_eyes')}
              disabled={saving}
            >
              {saving ? '…' : 'Toggle'}
            </Button>
          </div>
          <div className="flex items-center justify-between">
            <div>
              <span className="text-sm text-[var(--color-ink)]">Contract four-eyes approval</span>
              <p className="text-xs text-[var(--color-ink-muted)]">
                Requires a second approver for contract execution.
              </p>
            </div>
            <Badge tone={tenant.contract_four_eyes ? 'success' : 'neutral'}>
              {tenant.contract_four_eyes ? 'On' : 'Off'}
            </Badge>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => toggle('contract_four_eyes')}
              disabled={saving}
            >
              {saving ? '…' : 'Toggle'}
            </Button>
          </div>
          <div className="flex items-center justify-between">
            <div>
              <span className="text-sm text-[var(--color-ink)]">Contract approval threshold</span>
              <p className="text-xs text-[var(--color-ink-muted)]">
                Minimum approval threshold for contracts.
              </p>
            </div>
            <Input
              type="number"
              step="0.01"
              min="0"
              value={tenant.contract_approval_threshold.toString()}
              onChange={(e) => {
                if (tenant) {
                  saveMut.mutate({ contract_approval_threshold: parseFloat(e.target.value) || 0 })
                }
              }}
              disabled={saving}
            />
          </div>
          <div className="flex items-center justify-between">
            <div>
              <span className="text-sm text-[var(--color-ink)]">AI routing policy</span>
              <p className="text-xs text-[var(--color-ink-muted)]">
                Default AI model routing policy.
              </p>
            </div>
            <Input
              value={tenant.ai_routing_policy}
              onChange={(e) => {
                if (tenant) {
                  saveMut.mutate({ ai_routing_policy: e.target.value })
                }
              }}
              disabled={saving}
              placeholder="default"
            />
          </div>
        </div>
      </Card>

      {saving && (
        <Alert tone="info">Saving settings…</Alert>
      )}

      {feedback && !saving && (
        <Alert tone={feedbackTone}>{feedback}</Alert>
      )}
    </div>
  )
}
