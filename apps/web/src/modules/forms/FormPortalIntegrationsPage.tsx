import { useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Button } from '../../shared/theme/Button'
import { Card } from '../../shared/theme/Card'
import { Badge } from '../../shared/theme/Badge'
import {
  createApiKey,
  createIntegrationWebhook,
  getPortalConfig,
  listApiKeys,
  listIntegrationWebhooks,
  revokeApiKey,
  upsertPortalConfig,
  verifyPortalDomain,
} from './api'

export function FormPortalIntegrationsPage() {
  const qc = useQueryClient()
  const portalQuery = useQuery({ queryKey: ['forms-portal'], queryFn: getPortalConfig })
  const keysQuery = useQuery({ queryKey: ['platform-api-keys'], queryFn: listApiKeys })
  const hooksQuery = useQuery({
    queryKey: ['platform-integration-webhooks'],
    queryFn: listIntegrationWebhooks,
  })

  const [portalSlug, setPortalSlug] = useState('')
  const [brandName, setBrandName] = useState('')
  const [customDomain, setCustomDomain] = useState('')
  const [portalPublished, setPortalPublished] = useState(false)
  const [portalMsg, setPortalMsg] = useState<string | null>(null)

  const [keyName, setKeyName] = useState('')
  const [createdSecretKey, setCreatedSecretKey] = useState<string | null>(null)

  const [whName, setWhName] = useState('')
  const [whUrl, setWhUrl] = useState('')
  const [whSecret, setWhSecret] = useState<string | null>(null)

  const savePortalMut = useMutation({
    mutationFn: () =>
      upsertPortalConfig({
        portal_slug: portalSlug || portalQuery.data?.portal?.portal_slug || 'rooman-portal',
        brand_name: brandName || portalQuery.data?.portal?.brand_name || 'Rooman Forms Portal',
        custom_domain: customDomain || portalQuery.data?.portal?.custom_domain || null,
        published: portalPublished,
      }),
    onSuccess: (res) => {
      setPortalMsg(`Portal "${res.portal_slug}" saved (TLS status: ${res.tls_status}).`)
      void qc.invalidateQueries({ queryKey: ['forms-portal'] })
    },
  })

  const verifyDomainMut = useMutation({
    mutationFn: verifyPortalDomain,
    onSuccess: (res) => {
      setPortalMsg(
        res.dns_verified
          ? `DNS TXT verified for ${res.custom_domain}. TLS status: ${res.tls_status}.`
          : `DNS TXT record not found yet for ${res.custom_domain} (status: ${res.tls_status}).`,
      )
      void qc.invalidateQueries({ queryKey: ['forms-portal'] })
    },
  })

  const createKeyMut = useMutation({
    mutationFn: () =>
      createApiKey({
        name: keyName.trim() || 'Forms Integration Key',
        scopes: ['forms.read', 'submissions.read', 'submissions.write'],
      }),
    onSuccess: (res) => {
      setCreatedSecretKey(res.api_key ?? null)
      setKeyName('')
      void qc.invalidateQueries({ queryKey: ['platform-api-keys'] })
    },
  })

  const revokeKeyMut = useMutation({
    mutationFn: (id: string) => revokeApiKey(id),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['platform-api-keys'] }),
  })

  const createWhMut = useMutation({
    mutationFn: () =>
      createIntegrationWebhook({
        product: 'forms',
        name: whName.trim() || 'Forms Webhook',
        url: whUrl.trim(),
        events: ['form.submission.submitted'],
      }),
    onSuccess: (res) => {
      setWhSecret(res.secret_hmac ?? null)
      setWhName('')
      setWhUrl('')
      void qc.invalidateQueries({ queryKey: ['platform-integration-webhooks'] })
    },
  })

  const portal = portalQuery.data?.portal

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">
            Forms Portal, Integrations & API Keys
          </h1>
          <p className="text-sm text-slate-600">
            Configure tenant-branded portals, custom-domain DNS verification, REST API keys, and
            signed webhooks.
          </p>
        </div>
        <Link to="/forms" className="text-sm font-medium text-[#2D7A3E] hover:underline">
          Back to Forms
        </Link>
      </div>

      <Card className="space-y-4 p-5">
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-semibold text-slate-900">Branded Portal & Custom Domain</h2>
          {portal && (
            <Badge tone={portal.dns_verified ? 'success' : 'warning'}>{portal.tls_status}</Badge>
          )}
        </div>
        {portalMsg && (
          <div
            role="status"
            className="rounded border border-emerald-200 bg-emerald-50 p-3 text-sm"
          >
            {portalMsg}
          </div>
        )}
        <form
          onSubmit={(e: FormEvent) => {
            e.preventDefault()
            savePortalMut.mutate()
          }}
          className="grid gap-3 md:grid-cols-2"
        >
          <label className="text-sm">
            <span className="mb-1 block font-medium text-slate-700">Portal Slug</span>
            <input
              value={portalSlug || portal?.portal_slug || ''}
              onChange={(e) => setPortalSlug(e.target.value)}
              placeholder="acme-intake"
              className="w-full rounded border border-slate-300 px-3 py-2 text-sm"
            />
          </label>
          <label className="text-sm">
            <span className="mb-1 block font-medium text-slate-700">Brand Name</span>
            <input
              value={brandName || portal?.brand_name || ''}
              onChange={(e) => setBrandName(e.target.value)}
              placeholder="Acme Vendor Portal"
              className="w-full rounded border border-slate-300 px-3 py-2 text-sm"
            />
          </label>
          <label className="text-sm">
            <span className="mb-1 block font-medium text-slate-700">Custom Domain (Optional)</span>
            <input
              value={customDomain || portal?.custom_domain || ''}
              onChange={(e) => setCustomDomain(e.target.value)}
              placeholder="forms.acme.example"
              className="w-full rounded border border-slate-300 px-3 py-2 text-sm"
            />
          </label>
          <label className="flex items-center gap-2 pt-6 text-sm text-slate-700">
            <input
              type="checkbox"
              checked={portalPublished || Boolean(portal?.published)}
              onChange={(e) => setPortalPublished(e.target.checked)}
            />
            Publish tenant portal
          </label>
          <div className="flex flex-wrap gap-2 md:col-span-2">
            <Button type="submit" disabled={savePortalMut.isPending}>
              Save Portal Settings
            </Button>
            {portal?.custom_domain && (
              <Button
                type="button"
                variant="secondary"
                onClick={() => verifyDomainMut.mutate()}
                disabled={verifyDomainMut.isPending}
              >
                Verify DNS TXT Record
              </Button>
            )}
          </div>
        </form>
        {portal?.custom_domain && (
          <div className="rounded bg-slate-50 p-3 text-xs text-slate-700">
            <p className="font-semibold">DNS TXT Verification Record</p>
            <p>
              Host: <code>{portal.verification_record_name}</code>
            </p>
            <p>
              Value: <code>{portal.verification_record_value}</code>
            </p>
            <p className="mt-1 text-slate-500">
              Note: DNS verification does not automatically provision TLS certificates;
              reverse-proxy/ACME configuration is still required before HTTPS is live.
            </p>
          </div>
        )}
      </Card>

      <Card className="space-y-4 p-5">
        <h2 className="text-lg font-semibold text-slate-900">Tenant REST API Keys</h2>
        {createdSecretKey && (
          <div role="status" className="rounded border border-amber-300 bg-amber-50 p-3 text-xs">
            <p className="font-semibold">Copy this API key now — it will not be shown again:</p>
            <code className="break-all">{createdSecretKey}</code>
          </div>
        )}
        <div className="flex flex-wrap gap-2">
          <input
            value={keyName}
            onChange={(e) => setKeyName(e.target.value)}
            placeholder="API key name"
            className="rounded border border-slate-300 px-3 py-2 text-sm"
          />
          <Button
            type="button"
            onClick={() => createKeyMut.mutate()}
            disabled={createKeyMut.isPending}
          >
            Create API Key
          </Button>
        </div>
        <ul className="divide-y divide-slate-200 text-sm">
          {(keysQuery.data?.items ?? []).map((k) => (
            <li key={k.id} className="flex items-center justify-between py-2">
              <div>
                <span className="font-medium">{k.name}</span>{' '}
                <code className="text-xs text-slate-500">{k.key_prefix}…</code>{' '}
                <Badge tone={k.active ? 'success' : 'neutral'}>
                  {k.active ? 'active' : 'revoked'}
                </Badge>
              </div>
              {k.active && (
                <Button type="button" variant="secondary" onClick={() => revokeKeyMut.mutate(k.id)}>
                  Revoke
                </Button>
              )}
            </li>
          ))}
        </ul>
      </Card>

      <Card className="space-y-4 p-5">
        <h2 className="text-lg font-semibold text-slate-900">Signed Platform Webhooks</h2>
        {whSecret && (
          <div role="status" className="rounded border border-amber-300 bg-amber-50 p-3 text-xs">
            Webhook HMAC secret: <code className="break-all">{whSecret}</code>
          </div>
        )}
        <div className="flex flex-wrap gap-2">
          <input
            value={whName}
            onChange={(e) => setWhName(e.target.value)}
            placeholder="Webhook name"
            className="rounded border border-slate-300 px-3 py-2 text-sm"
          />
          <input
            value={whUrl}
            onChange={(e) => setWhUrl(e.target.value)}
            placeholder="https://hooks.example.com/forms"
            className="min-w-64 rounded border border-slate-300 px-3 py-2 text-sm"
          />
          <Button
            type="button"
            onClick={() => createWhMut.mutate()}
            disabled={!whUrl.trim() || createWhMut.isPending}
          >
            Add Webhook
          </Button>
        </div>
        <ul className="divide-y divide-slate-200 text-sm">
          {(hooksQuery.data?.items ?? []).map((w) => (
            <li key={w.id} className="py-2">
              <span className="font-medium">{w.name}</span> —{' '}
              <code className="text-xs text-slate-600">{w.url}</code>
            </li>
          ))}
        </ul>
      </Card>
    </div>
  )
}
