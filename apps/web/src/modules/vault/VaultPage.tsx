import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { ApiError } from '../../services/api'
import { useAuth } from '../../services/auth'
import { Button, IconVault, PageHeader, StatCard } from '../../shared/theme'
import { createVaultItem, generateVaultPassword, listVaultItems } from './api'
import type { VaultItemKind, VaultItemStatus } from './types'

const PAGE_SIZE = 20
const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

export function VaultPage() {
  const { can } = useAuth()
  const qc = useQueryClient()

  const canReadMeta = can('vault.item.read_meta')
  const canCreate = can('vault.item.create')
  const hasAnyVaultAccess =
    canReadMeta ||
    canCreate ||
    can('vault.item.request_access') ||
    can('vault.item.grant') ||
    can('vault.item.reveal')

  const [search, setSearch] = useState('')
  const [kindFilter, setKindFilter] = useState<VaultItemKind | ''>('')
  const [statusFilter, setStatusFilter] = useState<VaultItemStatus | ''>('')
  const [rotationDueOnly, setRotationDueOnly] = useState(false)
  const [offset, setOffset] = useState(0)

  const [showCreate, setShowCreate] = useState(false)
  const [kind, setKind] = useState<VaultItemKind>('api_key')
  const [name, setName] = useState('')
  const [secretValue, setSecretValue] = useState('')
  const [description, setDescription] = useState('')
  const [tagsInput, setTagsInput] = useState('')
  const [rotationDueOn, setRotationDueOn] = useState('')
  const [feedback, setFeedback] = useState<string | null>(null)

  const itemsQuery = useQuery({
    queryKey: ['vault-items', { kindFilter, statusFilter, rotationDueOnly, offset }],
    queryFn: () =>
      listVaultItems({
        kind: kindFilter || undefined,
        status: statusFilter || undefined,
        rotation_due_only: rotationDueOnly || undefined,
        limit: PAGE_SIZE,
        offset,
      }),
    enabled: canReadMeta,
  })

  const clearCreateForm = () => {
    setSecretValue('')
    setName('')
    setDescription('')
    setTagsInput('')
    setRotationDueOn('')
    setShowCreate(false)
  }

  const createMut = useMutation({
    mutationFn: () =>
      createVaultItem({
        kind,
        name: name.trim(),
        secret_value: secretValue,
        description: description.trim() || null,
        tags: tagsInput
          .split(',')
          .map((t) => t.trim())
          .filter(Boolean),
        rotation_due_on: rotationDueOn || null,
      }),
    onSuccess: (created) => {
      clearCreateForm()
      setFeedback(
        `Vault item "${created.name}" created (secret encrypted and never shown in lists).`,
      )
      void qc.invalidateQueries({ queryKey: ['vault-items'] })
    },
  })

  if (!hasAnyVaultAccess) {
    return (
      <section>
        <h1 className="mb-2 text-2xl font-semibold">Vault</h1>
        <p role="alert" className="text-sm text-slate-700">
          You do not have permission to access Vault items.
        </p>
      </section>
    )
  }

  const rawItems = itemsQuery.data?.items ?? []
  const q = search.trim().toLowerCase()
  const filteredItems = q
    ? rawItems.filter(
        (item) =>
          item.name.toLowerCase().includes(q) ||
          (item.description ?? '').toLowerCase().includes(q) ||
          item.tags.some((t) => t.toLowerCase().includes(q)),
      )
    : rawItems

  const submitCreate = (e: FormEvent) => {
    e.preventDefault()
    setFeedback(null)
    createMut.mutate()
  }

  const activeCount = rawItems.filter((i) => i.status === 'active').length
  const dueCount = rawItems.filter((i) => Boolean(i.rotation_due_on)).length

  return (
    <section className="mx-auto max-w-7xl space-y-6">
      <PageHeader
        eyebrow="Rooman Trust · Secrets & Keys"
        title="Vault"
        description="Envelope-encrypted credentials and secrets. Metadata only; reveals require permission, an active grant, and justification."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Link
              to="/vault/health"
              className="rounded-[var(--radius-pill)] border border-[var(--color-border-strong)] px-4 py-2 text-sm font-medium hover:bg-[var(--color-surface-subtle)]"
            >
              Health &amp; Policies
            </Link>
            <Link
              to="/security-dashboard"
              className="rounded-[var(--radius-pill)] border border-[var(--color-border-strong)] px-4 py-2 text-sm font-medium hover:bg-[var(--color-surface-subtle)]"
            >
              Security &amp; SIEM
            </Link>
            <Link
              to="/enterprise-identity"
              className="rounded-[var(--radius-pill)] border border-[var(--color-border-strong)] px-4 py-2 text-sm font-medium hover:bg-[var(--color-surface-subtle)]"
            >
              Enterprise IAM
            </Link>
            <Link
              to="/security"
              className="rounded-[var(--radius-pill)] border border-[var(--color-border-strong)] px-4 py-2 text-sm font-medium hover:bg-[var(--color-surface-subtle)]"
            >
              Security & MFA
            </Link>
            {canCreate && (
              <Button
                type="button"
                onClick={() => {
                  setFeedback(null)
                  if (showCreate) {
                    clearCreateForm()
                  } else {
                    setShowCreate(true)
                  }
                }}
              >
                {showCreate ? 'Cancel' : 'New Vault Item'}
              </Button>
            )}
          </div>
        }
      />

      <div className="grid gap-4 sm:grid-cols-3">
        <StatCard
          label="Vault Items"
          value={itemsQuery.isPending ? '…' : rawItems.length}
          hint="Metadata-only index"
          accent="brand"
          icon={<IconVault className="h-5 w-5" />}
        />
        <StatCard
          label="Active Secrets"
          value={itemsQuery.isPending ? '…' : activeCount}
          hint="AES-256-GCM envelope encrypted"
          accent="success"
        />
        <StatCard
          label="Rotation Scheduled"
          value={itemsQuery.isPending ? '…' : dueCount}
          hint="Items with rotation date"
          accent="gold"
        />
      </div>

      {feedback && (
        <p
          role="status"
          className="rounded border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-900"
        >
          {feedback}
        </p>
      )}
      {createMut.error && (
        <p
          role="alert"
          className="rounded border border-red-200 bg-red-50 p-3 text-sm text-red-800"
        >
          {errText(createMut.error)}
        </p>
      )}

      {showCreate && canCreate && (
        <form
          onSubmit={submitCreate}
          className="space-y-3 rounded border border-slate-200 bg-white p-4 shadow-sm"
        >
          <h2 className="text-lg font-medium">Create Vault Item</h2>
          <div className="grid gap-3 md:grid-cols-2">
            <label className="block text-sm">
              <span className="font-medium">Kind</span>
              <select
                value={kind}
                onChange={(e) => setKind(e.target.value as VaultItemKind)}
                className="mt-1 w-full rounded border px-2 py-1.5"
              >
                <option value="api_key">API Key</option>
                <option value="credential">Credential</option>
                <option value="certificate">Certificate</option>
                <option value="secret_note">Secret Note</option>
              </select>
            </label>
            <label className="block text-sm">
              <span className="font-medium">Name</span>
              <input
                required
                maxLength={200}
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="mt-1 w-full rounded border px-2 py-1.5"
              />
            </label>
            <div className="block text-sm md:col-span-2">
              <div className="flex items-center justify-between">
                <label htmlFor="vault-secret-value" className="font-medium">
                  Secret value
                </label>
                <button
                  type="button"
                  onClick={async () => {
                    try {
                      const res = await generateVaultPassword({
                        length: 20,
                        include_upper: true,
                        include_lower: true,
                        include_digits: true,
                        include_symbols: true,
                        exclude_ambiguous: true,
                      })
                      setSecretValue(res.password)
                    } catch {
                      // ignore generator error
                    }
                  }}
                  className="text-xs font-medium text-[var(--color-accent)] hover:underline"
                >
                  Generate Strong Password
                </button>
              </div>
              <input
                id="vault-secret-value"
                required
                type="password"
                autoComplete="off"
                value={secretValue}
                onChange={(e) => setSecretValue(e.target.value)}
                className="mt-1 w-full rounded border px-2 py-1.5 font-mono"
              />
            </div>
            <label className="block text-sm md:col-span-2">
              <span className="font-medium">Description (non-secret)</span>
              <input
                maxLength={1000}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                className="mt-1 w-full rounded border px-2 py-1.5"
              />
            </label>
            <label className="block text-sm">
              <span className="font-medium">Tags (comma-separated)</span>
              <input
                value={tagsInput}
                onChange={(e) => setTagsInput(e.target.value)}
                placeholder="prod, billing"
                className="mt-1 w-full rounded border px-2 py-1.5"
              />
            </label>
            <label className="block text-sm">
              <span className="font-medium">Rotation due date</span>
              <input
                type="date"
                value={rotationDueOn}
                onChange={(e) => setRotationDueOn(e.target.value)}
                className="mt-1 w-full rounded border px-2 py-1.5"
              />
            </label>
          </div>
          <div className="flex gap-2">
            <button
              type="submit"
              disabled={createMut.isPending}
              className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white disabled:opacity-50"
            >
              {createMut.isPending ? 'Encrypting…' : 'Create Item'}
            </button>
            <button
              type="button"
              onClick={clearCreateForm}
              className="rounded border px-3 py-1.5 text-sm"
            >
              Cancel
            </button>
          </div>
        </form>
      )}

      {!canReadMeta ? (
        <p
          role="alert"
          className="rounded border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900"
        >
          You lack <code>vault.item.read_meta</code> to browse Vault metadata.
        </p>
      ) : (
        <>
          <div className="flex flex-wrap items-end gap-3 rounded border border-slate-200 bg-white p-3">
            <label className="text-sm">
              <span className="block font-medium">Search metadata</span>
              <input
                type="search"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Name, description, tag"
                className="mt-1 rounded border px-2 py-1"
              />
            </label>
            <label className="text-sm">
              <span className="block font-medium">Kind</span>
              <select
                value={kindFilter}
                onChange={(e) => {
                  setKindFilter(e.target.value as VaultItemKind | '')
                  setOffset(0)
                }}
                className="mt-1 rounded border px-2 py-1"
              >
                <option value="">All kinds</option>
                <option value="api_key">api_key</option>
                <option value="credential">credential</option>
                <option value="certificate">certificate</option>
                <option value="secret_note">secret_note</option>
              </select>
            </label>
            <label className="text-sm">
              <span className="block font-medium">Status</span>
              <select
                value={statusFilter}
                onChange={(e) => {
                  setStatusFilter(e.target.value as VaultItemStatus | '')
                  setOffset(0)
                }}
                className="mt-1 rounded border px-2 py-1"
              >
                <option value="">All statuses</option>
                <option value="active">active</option>
                <option value="archived">archived</option>
              </select>
            </label>
            <label className="flex items-center gap-2 pb-1 text-sm">
              <input
                type="checkbox"
                checked={rotationDueOnly}
                onChange={(e) => {
                  setRotationDueOnly(e.target.checked)
                  setOffset(0)
                }}
              />
              <span>Rotation due only</span>
            </label>
          </div>

          {itemsQuery.isLoading ? (
            <p className="text-sm text-slate-600">Loading Vault metadata…</p>
          ) : itemsQuery.isError ? (
            <div
              role="alert"
              className="rounded border border-red-200 bg-red-50 p-3 text-sm text-red-800"
            >
              <span>{errText(itemsQuery.error)}</span>
              <button
                type="button"
                onClick={() => void itemsQuery.refetch()}
                className="ml-3 underline"
              >
                Retry
              </button>
            </div>
          ) : filteredItems.length === 0 ? (
            <p className="rounded border border-slate-200 bg-white p-4 text-sm text-slate-600">
              No Vault items match the current filters.
            </p>
          ) : (
            <div className="overflow-x-auto rounded border border-slate-200 bg-white">
              <table className="w-full text-left text-sm">
                <thead className="border-b bg-slate-50 text-xs uppercase text-slate-600">
                  <tr>
                    <th className="px-3 py-2">Name</th>
                    <th className="px-3 py-2">Kind</th>
                    <th className="px-3 py-2">Tags</th>
                    <th className="px-3 py-2">Status</th>
                    <th className="px-3 py-2">Rotation due</th>
                    <th className="px-3 py-2">Secret</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {filteredItems.map((item) => (
                    <tr key={item.id} className="hover:bg-slate-50">
                      <td className="px-3 py-2 font-medium">
                        <Link to={`/vault/${item.id}`} className="text-blue-700 hover:underline">
                          {item.name}
                        </Link>
                        {item.description && (
                          <div className="text-xs font-normal text-slate-500">
                            {item.description}
                          </div>
                        )}
                      </td>
                      <td className="px-3 py-2">{item.kind}</td>
                      <td className="px-3 py-2">{item.tags.join(', ') || '—'}</td>
                      <td className="px-3 py-2">{item.status}</td>
                      <td className="px-3 py-2">{item.rotation_due_on ?? '—'}</td>
                      <td className="px-3 py-2 font-mono text-slate-400">••••••••</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <div className="flex items-center justify-between text-sm">
            <button
              type="button"
              disabled={offset === 0}
              onClick={() => setOffset((prev) => Math.max(0, prev - PAGE_SIZE))}
              className="rounded border px-3 py-1 disabled:opacity-40"
            >
              Previous
            </button>
            <span className="text-slate-600">
              Showing {rawItems.length} items (offset {offset})
            </span>
            <button
              type="button"
              disabled={rawItems.length < PAGE_SIZE}
              onClick={() => setOffset((prev) => prev + PAGE_SIZE)}
              className="rounded border px-3 py-1 disabled:opacity-40"
            >
              Next
            </button>
          </div>
        </>
      )}
    </section>
  )
}
