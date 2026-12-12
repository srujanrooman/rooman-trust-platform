import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ApiError } from '../../services/api'
import { useAuth } from '../../services/auth'
import {
  approveVaultGrant,
  archiveVaultItem,
  autoRotateVaultItem,
  createDirectVaultGrant,
  denyVaultGrant,
  expireVaultGrant,
  getVaultItem,
  listVaultAccessLog,
  listVaultGrants,
  listVaultItemVersions,
  requestVaultAccess,
  restoreVaultItemVersion,
  revealVaultItem,
  revokeVaultGrant,
  rotateVaultItem,
  updateVaultItemMetadata,
} from './api'

const AUTO_REMASK_MS = 30_000
const LOG_PAGE_SIZE = 10
const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

function formatRemaining(expiresAtIso: string, status: string): string {
  if (status !== 'active') return '—'
  const diffMs = new Date(expiresAtIso).getTime() - Date.now()
  if (Number.isNaN(diffMs) || diffMs <= 0) return 'Expired'
  const mins = Math.ceil(diffMs / 60_000)
  if (mins < 60) return `${mins}m remaining`
  const hrs = Math.floor(mins / 60)
  return `${hrs}h ${mins % 60}m remaining`
}

export function VaultItemDetailPage() {
  const { id = '' } = useParams<{ id: string }>()
  const { state, can } = useAuth()
  const qc = useQueryClient()

  const canReadMeta = can('vault.item.read_meta')
  const canUpdate = can('vault.item.update')
  const canRotate = can('vault.item.rotate')
  const canArchive = can('vault.item.archive')
  const canReveal = can('vault.item.reveal')
  const canGrant = can('vault.item.grant')
  const canRequestAccess = can('vault.item.request_access')
  const currentUserId = state.status === 'authenticated' ? state.me.user.id : ''

  // Ephemeral reveal state: never stored in query cache, URL, or web storage.
  const [showRevealModal, setShowRevealModal] = useState(false)
  const [revealJustification, setRevealJustification] = useState('')
  const [stepUpRequired, setStepUpRequired] = useState(false)
  const [stepUpTotp, setStepUpTotp] = useState('')
  const [stepUpPassword, setStepUpPassword] = useState('')
  const [revealedSecret, setRevealedSecret] = useState<string | null>(null)
  const [revealNotice, setRevealNotice] = useState<string | null>(null)
  const [revealError, setRevealError] = useState<string | null>(null)
  const [isRevealing, setIsRevealing] = useState(false)

  const mountedRef = useRef(true)
  const revealOpenRef = useRef(false)
  const attemptIdRef = useRef(0)
  const remaskTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  const clearRemaskTimer = useCallback(() => {
    if (remaskTimerRef.current !== null) {
      clearTimeout(remaskTimerRef.current)
      remaskTimerRef.current = null
    }
  }, [])

  const maskAndCloseReveal = useCallback(
    (notice: string | null = null) => {
      attemptIdRef.current += 1
      revealOpenRef.current = false
      clearRemaskTimer()
      setRevealedSecret(null)
      setShowRevealModal(false)
      setRevealJustification('')
      setStepUpRequired(false)
      setStepUpTotp('')
      setStepUpPassword('')
      setRevealError(null)
      setRevealNotice(notice)
    },
    [clearRemaskTimer],
  )

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      attemptIdRef.current += 1
      revealOpenRef.current = false
      clearRemaskTimer()
      setRevealedSecret(null)
    }
  }, [clearRemaskTimer])

  // Immediately mask when switching items or losing authentication.
  useEffect(() => {
    maskAndCloseReveal(null)
  }, [id, maskAndCloseReveal])

  useEffect(() => {
    if (state.status !== 'authenticated') {
      maskAndCloseReveal(null)
    }
  }, [state.status, maskAndCloseReveal])

  const [logOffset, setLogOffset] = useState(0)
  const itemQuery = useQuery({
    queryKey: ['vault-item', id],
    queryFn: () => getVaultItem(id),
    enabled: Boolean(id) && canReadMeta,
  })
  const grantsQuery = useQuery({
    queryKey: ['vault-grants', id],
    queryFn: () => listVaultGrants(id, { limit: 100, offset: 0 }),
    enabled: Boolean(id) && canReadMeta,
  })
  const logsQuery = useQuery({
    queryKey: ['vault-access-log', id, logOffset],
    queryFn: () => listVaultAccessLog(id, { limit: LOG_PAGE_SIZE, offset: logOffset }),
    enabled: Boolean(id) && canReadMeta,
  })
  const versionsQuery = useQuery({
    queryKey: ['vault-versions', id],
    queryFn: () => listVaultItemVersions(id),
    enabled: Boolean(id) && canReadMeta,
  })

  // Metadata editing state
  const [editingMeta, setEditingMeta] = useState(false)
  const [metaName, setMetaName] = useState('')
  const [metaDesc, setMetaDesc] = useState('')
  const [metaTags, setMetaTags] = useState('')
  const [metaRotDate, setMetaRotDate] = useState('')

  // Rotation & Archive state
  const [showRotate, setShowRotate] = useState(false)
  const [rotateSecret, setRotateSecret] = useState('')
  const [rotateDue, setRotateDue] = useState('')
  const [rotateAdapter, setRotateAdapter] = useState('rooman_api_key')
  const [rotateTargetRef, setRotateTargetRef] = useState('')
  const [showArchive, setShowArchive] = useState(false)
  const [archiveReason, setArchiveReason] = useState('')

  // Grant request & direct grant state
  const [reqJust, setReqJust] = useState('')
  const [reqTtl, setReqTtl] = useState(24)
  const [directUserId, setDirectUserId] = useState('')
  const [directJust, setDirectJust] = useState('')
  const [directTtl, setDirectTtl] = useState(24)
  const [denyTargetId, setDenyTargetId] = useState<string | null>(null)
  const [denyReason, setDenyReason] = useState('')
  const [actionMsg, setActionMsg] = useState<string | null>(null)

  const refreshAll = () => {
    void qc.invalidateQueries({ queryKey: ['vault-item', id] })
    void qc.invalidateQueries({ queryKey: ['vault-grants', id] })
    void qc.invalidateQueries({ queryKey: ['vault-access-log', id] })
    void qc.invalidateQueries({ queryKey: ['vault-items'] })
  }

  const metaMut = useMutation({
    mutationFn: () =>
      updateVaultItemMetadata(id, {
        name: metaName.trim(),
        description: metaDesc.trim() || null,
        tags: metaTags
          .split(',')
          .map((t) => t.trim())
          .filter(Boolean),
        rotation_due_on: metaRotDate || null,
      }),
    onSuccess: () => {
      setEditingMeta(false)
      setActionMsg('Metadata updated (secret payload unchanged).')
      refreshAll()
    },
  })

  const rotateMut = useMutation({
    mutationFn: () =>
      rotateVaultItem(id, {
        secret_value: rotateSecret,
        rotation_due_on: rotateDue || null,
      }),
    onSuccess: () => {
      setRotateSecret('')
      setRotateDue('')
      setShowRotate(false)
      setActionMsg('Secret rotated with a new encryption key.')
      qc.invalidateQueries({ queryKey: ['vault-versions', id] })
      refreshAll()
    },
  })

  const autoRotateMut = useMutation({
    mutationFn: () =>
      autoRotateVaultItem(id, {
        adapter: rotateAdapter,
        target_ref: rotateTargetRef.trim() || undefined,
      }),
    onSuccess: (res) => {
      if (res.status === 'succeeded') {
        setActionMsg(`Auto-rotation succeeded via ${rotateAdapter}.`)
        qc.invalidateQueries({ queryKey: ['vault-versions', id] })
        refreshAll()
      } else {
        setActionMsg(`Auto-rotation failed safely: ${res.error ?? 'adapter error'}`)
      }
    },
  })

  const restoreVersionMut = useMutation({
    mutationFn: (versionNo: number) => restoreVaultItemVersion(id, versionNo),
    onSuccess: () => {
      setActionMsg('Restored credential version with a fresh DEK.')
      qc.invalidateQueries({ queryKey: ['vault-versions', id] })
      refreshAll()
    },
  })

  const archiveMut = useMutation({
    mutationFn: () => archiveVaultItem(id, archiveReason.trim() || undefined),
    onSuccess: () => {
      setArchiveReason('')
      setShowArchive(false)
      maskAndCloseReveal(null)
      setActionMsg('Vault item archived.')
      refreshAll()
    },
  })

  const reqAccessMut = useMutation({
    mutationFn: () => requestVaultAccess(id, { justification: reqJust.trim(), ttl_hours: reqTtl }),
    onSuccess: () => {
      setReqJust('')
      setActionMsg('Access request submitted.')
      refreshAll()
    },
  })

  const directGrantMut = useMutation({
    mutationFn: () =>
      createDirectVaultGrant(id, {
        principal_id: directUserId.trim(),
        justification: directJust.trim(),
        ttl_hours: directTtl,
      }),
    onSuccess: () => {
      setDirectUserId('')
      setDirectJust('')
      setActionMsg('Direct time-boxed grant issued.')
      refreshAll()
    },
  })

  const approveMut = useMutation({
    mutationFn: (grantId: string) => approveVaultGrant(grantId),
    onSuccess: () => {
      setActionMsg('Grant approved.')
      refreshAll()
    },
  })

  const denyMut = useMutation({
    mutationFn: () => denyVaultGrant(denyTargetId ?? '', denyReason.trim()),
    onSuccess: () => {
      setDenyTargetId(null)
      setDenyReason('')
      setActionMsg('Grant denied.')
      refreshAll()
    },
  })

  const revokeMut = useMutation({
    mutationFn: (grantId: string) => revokeVaultGrant(grantId),
    onSuccess: () => {
      setActionMsg('Grant revoked.')
      refreshAll()
    },
  })

  const expireMut = useMutation({
    mutationFn: (grantId: string) => expireVaultGrant(grantId),
    onSuccess: () => {
      setActionMsg('Expired grant state recorded.')
      refreshAll()
    },
  })

  const handleConfirmReveal = async (e: FormEvent) => {
    e.preventDefault()
    const clean = revealJustification.trim()
    if (clean.length < 5) {
      setRevealError('Justification must be at least 5 characters.')
      return
    }
    const myAttempt = ++attemptIdRef.current
    setIsRevealing(true)
    setRevealError(null)
    setRevealNotice(null)
    try {
      const res = await revealVaultItem(id, clean, {
        totp_code: stepUpTotp.trim() || undefined,
        password: stepUpPassword || undefined,
      })
      if (!mountedRef.current || !revealOpenRef.current || attemptIdRef.current !== myAttempt) {
        // Discard stale response if closed, navigated away, or remasked.
        return
      }
      setStepUpRequired(false)
      setStepUpTotp('')
      setStepUpPassword('')
      setRevealedSecret(res.secret)
      clearRemaskTimer()
      remaskTimerRef.current = setTimeout(() => {
        if (!mountedRef.current) return
        setRevealedSecret(null)
        setRevealNotice('Secret automatically masked after 30 seconds.')
      }, AUTO_REMASK_MS)
      void qc.invalidateQueries({ queryKey: ['vault-access-log', id] })
    } catch (err) {
      if (!mountedRef.current || !revealOpenRef.current || attemptIdRef.current !== myAttempt) {
        return
      }
      const msg = errText(err)
      if (err instanceof ApiError && err.code === 'STEP_UP_REQUIRED') {
        setStepUpRequired(true)
      }
      setRevealError(msg)
    } finally {
      if (mountedRef.current && attemptIdRef.current === myAttempt) {
        setIsRevealing(false)
      }
    }
  }

  if (!canReadMeta && !canRequestAccess && !canReveal) {
    return (
      <section>
        <h1 className="mb-2 text-2xl font-semibold">Vault Item</h1>
        <p role="alert">You do not have permission to view this Vault item.</p>
      </section>
    )
  }

  const item = itemQuery.data
  const anyError =
    metaMut.error ??
    rotateMut.error ??
    archiveMut.error ??
    reqAccessMut.error ??
    directGrantMut.error ??
    approveMut.error ??
    denyMut.error ??
    revokeMut.error ??
    expireMut.error

  return (
    <section className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <Link to="/vault" className="text-sm text-blue-700 hover:underline">
            ← Back to Vault
          </Link>
          <h1 className="mt-1 text-2xl font-semibold">{item?.name ?? 'Vault Item'}</h1>
        </div>
        {item && (
          <div className="flex flex-wrap gap-2">
            {canReveal && item.status === 'active' && (
              <button
                type="button"
                onClick={() => {
                  revealOpenRef.current = true
                  setShowRevealModal(true)
                  setRevealError(null)
                  setRevealNotice(null)
                }}
                className="rounded bg-amber-700 px-3 py-1.5 text-sm text-white hover:bg-amber-800"
              >
                Reveal Secret
              </button>
            )}
            {canRotate && item.status === 'active' && (
              <button
                type="button"
                onClick={() => setShowRotate((v) => !v)}
                className="rounded border px-3 py-1.5 text-sm"
              >
                Rotate Secret
              </button>
            )}
            {canArchive && item.status === 'active' && (
              <button
                type="button"
                onClick={() => setShowArchive((v) => !v)}
                className="rounded border border-red-300 px-3 py-1.5 text-sm text-red-700"
              >
                Archive Item
              </button>
            )}
          </div>
        )}
      </div>

      {actionMsg && (
        <p
          role="status"
          className="rounded border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-900"
        >
          {actionMsg}
        </p>
      )}
      {anyError && (
        <p
          role="alert"
          className="rounded border border-red-200 bg-red-50 p-3 text-sm text-red-800"
        >
          {errText(anyError)}
        </p>
      )}

      {showRevealModal && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Reveal Vault Secret"
          className="space-y-3 rounded border-2 border-amber-400 bg-amber-50 p-4"
        >
          <div className="flex items-center justify-between">
            <h2 className="text-lg font-semibold text-amber-950">Sensitive Secret Reveal</h2>
            <button
              type="button"
              onClick={() => maskAndCloseReveal(null)}
              className="rounded border bg-white px-2 py-1 text-xs"
            >
              Close
            </button>
          </div>
          <p role="alert" className="text-sm text-amber-900">
            Warning: Secret values are sensitive and every reveal is immutably audited. Revealed
            values automatically mask after 30 seconds.
          </p>
          {revealNotice && (
            <p role="status" className="rounded bg-white p-2 text-sm text-slate-800">
              {revealNotice}
            </p>
          )}
          {revealError && (
            <p role="alert" className="rounded bg-red-100 p-2 text-sm text-red-800">
              {revealError}
            </p>
          )}
          {revealedSecret !== null ? (
            <div className="space-y-2 rounded border bg-white p-3">
              <div className="text-xs font-medium text-slate-500">Plaintext secret</div>
              <pre
                data-testid="revealed-secret-value"
                className="overflow-x-auto rounded bg-slate-900 p-2 font-mono text-sm text-emerald-300"
              >
                {revealedSecret}
              </pre>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => maskAndCloseReveal('Secret masked.')}
                  className="rounded bg-slate-900 px-3 py-1 text-xs text-white"
                >
                  Mask Secret
                </button>
                <button
                  type="button"
                  onClick={() => {
                    if (navigator.clipboard) {
                      void navigator.clipboard.writeText(revealedSecret)
                    }
                  }}
                  className="rounded border px-3 py-1 text-xs"
                >
                  Copy Secret
                </button>
              </div>
            </div>
          ) : (
            <form onSubmit={handleConfirmReveal} className="space-y-2">
              <label className="block text-sm">
                <span className="font-medium">Reveal justification (required, audited)</span>
                <input
                  required
                  minLength={5}
                  maxLength={500}
                  value={revealJustification}
                  onChange={(e) => setRevealJustification(e.target.value)}
                  placeholder="Reason for revealing this secret"
                  className="mt-1 w-full rounded border bg-white px-2 py-1.5"
                />
              </label>
              {stepUpRequired && (
                <div className="grid gap-2 rounded border border-amber-300 bg-white p-2.5 sm:grid-cols-2">
                  <label className="block text-xs">
                    <span className="font-medium">Step-up TOTP Code</span>
                    <input
                      value={stepUpTotp}
                      onChange={(e) => setStepUpTotp(e.target.value)}
                      placeholder="6-digit TOTP"
                      className="mt-1 w-full rounded border px-2 py-1 text-sm"
                    />
                  </label>
                  <label className="block text-xs">
                    <span className="font-medium">Or Account Password</span>
                    <input
                      type="password"
                      value={stepUpPassword}
                      onChange={(e) => setStepUpPassword(e.target.value)}
                      placeholder="Current password"
                      className="mt-1 w-full rounded border px-2 py-1 text-sm"
                    />
                  </label>
                </div>
              )}
              <div className="flex gap-2">
                <button
                  type="submit"
                  disabled={isRevealing}
                  className="rounded bg-amber-700 px-3 py-1.5 text-sm text-white disabled:opacity-50"
                >
                  {isRevealing ? 'Decrypting…' : 'Confirm Reveal'}
                </button>
                <button
                  type="button"
                  onClick={() => maskAndCloseReveal(null)}
                  className="rounded border bg-white px-3 py-1.5 text-sm"
                >
                  Cancel
                </button>
              </div>
            </form>
          )}
        </div>
      )}

      {itemQuery.isLoading ? (
        <p className="text-sm text-slate-600">Loading metadata…</p>
      ) : itemQuery.isError ? (
        <p role="alert" className="text-sm text-red-700">
          {errText(itemQuery.error)}
        </p>
      ) : (
        item && (
          <div className="space-y-3 rounded border border-slate-200 bg-white p-4">
            <div className="flex items-center justify-between">
              <h2 className="text-lg font-medium">Metadata (non-secret)</h2>
              {canUpdate && item.status === 'active' && (
                <button
                  type="button"
                  onClick={() => {
                    setMetaName(item.name)
                    setMetaDesc(item.description ?? '')
                    setMetaTags(item.tags.join(', '))
                    setMetaRotDate(item.rotation_due_on ?? '')
                    setEditingMeta((v) => !v)
                  }}
                  className="rounded border px-2 py-1 text-xs"
                >
                  {editingMeta ? 'Cancel Edit' : 'Edit Metadata'}
                </button>
              )}
            </div>
            {editingMeta ? (
              <form
                onSubmit={(e) => {
                  e.preventDefault()
                  metaMut.mutate()
                }}
                className="grid gap-3 md:grid-cols-2"
              >
                <label className="text-sm">
                  <span>Name</span>
                  <input
                    required
                    value={metaName}
                    onChange={(e) => setMetaName(e.target.value)}
                    className="mt-1 w-full rounded border px-2 py-1"
                  />
                </label>
                <label className="text-sm">
                  <span>Rotation due date</span>
                  <input
                    type="date"
                    value={metaRotDate}
                    onChange={(e) => setMetaRotDate(e.target.value)}
                    className="mt-1 w-full rounded border px-2 py-1"
                  />
                </label>
                <label className="text-sm md:col-span-2">
                  <span>Description</span>
                  <input
                    value={metaDesc}
                    onChange={(e) => setMetaDesc(e.target.value)}
                    className="mt-1 w-full rounded border px-2 py-1"
                  />
                </label>
                <label className="text-sm md:col-span-2">
                  <span>Tags</span>
                  <input
                    value={metaTags}
                    onChange={(e) => setMetaTags(e.target.value)}
                    className="mt-1 w-full rounded border px-2 py-1"
                  />
                </label>
                <div>
                  <button
                    type="submit"
                    disabled={metaMut.isPending}
                    className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white"
                  >
                    Save Metadata
                  </button>
                </div>
              </form>
            ) : (
              <dl className="grid gap-2 text-sm md:grid-cols-3">
                <div>
                  <dt className="text-slate-500">Kind</dt>
                  <dd>{item.kind}</dd>
                </div>
                <div>
                  <dt className="text-slate-500">Status</dt>
                  <dd>{item.status}</dd>
                </div>
                <div>
                  <dt className="text-slate-500">Secret</dt>
                  <dd className="font-mono text-slate-500">•••••••••••• (masked)</dd>
                </div>
                <div>
                  <dt className="text-slate-500">Key reference</dt>
                  <dd>{item.key_ref}</dd>
                </div>
                <div>
                  <dt className="text-slate-500">Rotation due</dt>
                  <dd>{item.rotation_due_on ?? '—'}</dd>
                </div>
                <div>
                  <dt className="text-slate-500">Tags</dt>
                  <dd>{item.tags.join(', ') || '—'}</dd>
                </div>
              </dl>
            )}
          </div>
        )
      )}

      {showRotate && canRotate && (
        <form
          onSubmit={(e) => {
            e.preventDefault()
            rotateMut.mutate()
          }}
          className="space-y-3 rounded border border-slate-200 bg-white p-4"
        >
          <h2 className="text-base font-medium">Confirm Secret Rotation</h2>
          <p className="text-xs text-slate-600">
            Re-encrypts this item with a new DEK and current key reference.
          </p>
          <div className="grid gap-3 md:grid-cols-2">
            <label className="text-sm">
              <span>New secret value</span>
              <input
                required
                type="password"
                autoComplete="off"
                value={rotateSecret}
                onChange={(e) => setRotateSecret(e.target.value)}
                className="mt-1 w-full rounded border px-2 py-1 font-mono"
              />
            </label>
            <label className="text-sm">
              <span>Next rotation due date</span>
              <input
                type="date"
                value={rotateDue}
                onChange={(e) => setRotateDue(e.target.value)}
                className="mt-1 w-full rounded border px-2 py-1"
              />
            </label>
          </div>
          <div className="flex gap-2">
            <button type="submit" className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white">
              Confirm Rotate
            </button>
            <button
              type="button"
              onClick={() => {
                setRotateSecret('')
                setShowRotate(false)
              }}
              className="rounded border px-3 py-1.5 text-sm"
            >
              Cancel
            </button>
          </div>
        </form>
      )}

      {showArchive && canArchive && (
        <form
          onSubmit={(e) => {
            e.preventDefault()
            archiveMut.mutate()
          }}
          className="space-y-3 rounded border border-red-200 bg-red-50 p-4"
        >
          <h2 className="text-base font-medium text-red-900">Confirm Archive Vault Item</h2>
          <label className="block text-sm">
            <span>Reason (optional)</span>
            <input
              value={archiveReason}
              onChange={(e) => setArchiveReason(e.target.value)}
              className="mt-1 w-full rounded border bg-white px-2 py-1"
            />
          </label>
          <div className="flex gap-2">
            <button type="submit" className="rounded bg-red-700 px-3 py-1.5 text-sm text-white">
              Confirm Archive
            </button>
            <button
              type="button"
              onClick={() => setShowArchive(false)}
              className="rounded border bg-white px-3 py-1.5 text-sm"
            >
              Cancel
            </button>
          </div>
        </form>
      )}

      <div className="space-y-4 rounded border border-slate-200 bg-white p-4">
        <div>
          <h2 className="text-lg font-medium">Reveal Grants</h2>
          <p className="text-xs text-slate-600">
            Four-eyes rule: requesters cannot approve their own access requests, and grant holders
            cannot grant access to themselves.
          </p>
        </div>

        {canRequestAccess && item?.status === 'active' && (
          <form
            onSubmit={(e) => {
              e.preventDefault()
              reqAccessMut.mutate()
            }}
            className="flex flex-wrap items-end gap-2 rounded bg-slate-50 p-3"
          >
            <label className="flex-1 text-sm">
              <span>Request access justification</span>
              <input
                required
                minLength={5}
                value={reqJust}
                onChange={(e) => setReqJust(e.target.value)}
                className="mt-1 w-full rounded border bg-white px-2 py-1"
              />
            </label>
            <label className="text-sm">
              <span>TTL (hours, max 168)</span>
              <input
                type="number"
                min={1}
                max={168}
                value={reqTtl}
                onChange={(e) => setReqTtl(Number(e.target.value))}
                className="mt-1 w-24 rounded border bg-white px-2 py-1"
              />
            </label>
            <button type="submit" className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white">
              Request Access
            </button>
          </form>
        )}

        {canGrant && item?.status === 'active' && (
          <form
            onSubmit={(e) => {
              e.preventDefault()
              directGrantMut.mutate()
            }}
            className="flex flex-wrap items-end gap-2 rounded bg-slate-50 p-3"
          >
            <label className="text-sm">
              <span>Target User ID</span>
              <input
                required
                value={directUserId}
                onChange={(e) => setDirectUserId(e.target.value)}
                placeholder="UUID"
                className="mt-1 w-56 rounded border bg-white px-2 py-1"
              />
            </label>
            <label className="flex-1 text-sm">
              <span>Direct grant justification</span>
              <input
                required
                minLength={5}
                value={directJust}
                onChange={(e) => setDirectJust(e.target.value)}
                className="mt-1 w-full rounded border bg-white px-2 py-1"
              />
            </label>
            <label className="text-sm">
              <span>TTL (hours)</span>
              <input
                type="number"
                min={1}
                max={168}
                value={directTtl}
                onChange={(e) => setDirectTtl(Number(e.target.value))}
                className="mt-1 w-24 rounded border bg-white px-2 py-1"
              />
            </label>
            <button type="submit" className="rounded border bg-white px-3 py-1.5 text-sm">
              Issue Direct Grant
            </button>
          </form>
        )}

        {denyTargetId && (
          <form
            onSubmit={(e) => {
              e.preventDefault()
              denyMut.mutate()
            }}
            className="flex flex-wrap items-end gap-2 rounded border border-red-200 bg-red-50 p-3"
          >
            <label className="flex-1 text-sm">
              <span>Denial reason (required)</span>
              <input
                required
                minLength={5}
                value={denyReason}
                onChange={(e) => setDenyReason(e.target.value)}
                className="mt-1 w-full rounded border bg-white px-2 py-1"
              />
            </label>
            <button type="submit" className="rounded bg-red-700 px-3 py-1.5 text-sm text-white">
              Confirm Deny
            </button>
            <button
              type="button"
              onClick={() => setDenyTargetId(null)}
              className="rounded border bg-white px-3 py-1.5 text-sm"
            >
              Cancel
            </button>
          </form>
        )}

        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b bg-slate-50 text-xs uppercase text-slate-600">
              <tr>
                <th className="px-2 py-1.5">Principal</th>
                <th className="px-2 py-1.5">Status</th>
                <th className="px-2 py-1.5">Justification</th>
                <th className="px-2 py-1.5">Expiry</th>
                <th className="px-2 py-1.5">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y">
              {(grantsQuery.data?.items ?? []).map((g) => (
                <tr key={g.id}>
                  <td className="px-2 py-1.5 font-mono text-xs">{g.principal_id}</td>
                  <td className="px-2 py-1.5">{g.status}</td>
                  <td className="px-2 py-1.5">{g.justification}</td>
                  <td className="px-2 py-1.5 text-xs">
                    {g.expires_at} ({formatRemaining(g.expires_at, g.status)})
                  </td>
                  <td className="px-2 py-1.5">
                    {canGrant && g.status === 'requested' && (
                      <div className="flex gap-1">
                        {g.requested_by !== currentUserId && (
                          <button
                            type="button"
                            onClick={() => approveMut.mutate(g.id)}
                            className="rounded bg-emerald-700 px-2 py-0.5 text-xs text-white"
                          >
                            Approve
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => {
                            setDenyTargetId(g.id)
                            setDenyReason('')
                          }}
                          className="rounded border px-2 py-0.5 text-xs"
                        >
                          Deny
                        </button>
                      </div>
                    )}
                    {canGrant && g.status === 'active' && (
                      <button
                        type="button"
                        onClick={() => revokeMut.mutate(g.id)}
                        className="rounded border border-red-300 px-2 py-0.5 text-xs text-red-700"
                      >
                        Revoke
                      </button>
                    )}
                    {canGrant && g.status === 'expired' && (
                      <button
                        type="button"
                        onClick={() => expireMut.mutate(g.id)}
                        className="rounded border px-2 py-0.5 text-xs"
                      >
                        Record Expiry
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {canRotate && item?.status === 'active' && (
        <div className="space-y-3 rounded border border-slate-200 bg-white p-4">
          <h2 className="text-lg font-medium">Automated Rotation</h2>
          <p className="text-xs text-slate-600">
            Execute a tested rotation adapter with safe failure recovery and audit logging.
          </p>
          <div className="flex flex-wrap items-end gap-3">
            <label className="text-sm">
              <span className="block font-medium">Adapter</span>
              <select
                value={rotateAdapter}
                onChange={(e) => setRotateAdapter(e.target.value)}
                className="mt-1 rounded border px-2 py-1.5"
              >
                <option value="rooman_api_key">rooman_api_key</option>
                <option value="http_webhook_adapter">http_webhook_adapter</option>
              </select>
            </label>
            <label className="min-w-[240px] flex-1 text-sm">
              <span className="block font-medium">Target reference (optional / webhook URL)</span>
              <input
                value={rotateTargetRef}
                onChange={(e) => setRotateTargetRef(e.target.value)}
                placeholder="https://internal.example/rotate"
                className="mt-1 w-full rounded border px-2 py-1.5"
              />
            </label>
            <button
              type="button"
              disabled={autoRotateMut.isPending}
              onClick={() => autoRotateMut.mutate()}
              className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white disabled:opacity-50"
            >
              {autoRotateMut.isPending ? 'Rotating…' : 'Run Auto-Rotate'}
            </button>
          </div>
          {autoRotateMut.isError && (
            <p className="text-xs text-red-700">{errText(autoRotateMut.error)}</p>
          )}
        </div>
      )}

      {canReadMeta && (
        <div className="space-y-3 rounded border border-slate-200 bg-white p-4">
          <h2 className="text-lg font-medium">Version History</h2>
          {(versionsQuery.data?.items.length ?? 0) === 0 ? (
            <p className="text-sm text-slate-600">No historical versions recorded yet.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b bg-slate-50 text-xs uppercase text-slate-600">
                  <tr>
                    <th className="px-2 py-1.5">Version</th>
                    <th className="px-2 py-1.5">Key Ref</th>
                    <th className="px-2 py-1.5">Strength</th>
                    <th className="px-2 py-1.5">Created</th>
                    {canRotate && item?.status === 'active' && (
                      <th className="px-2 py-1.5">Action</th>
                    )}
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {(versionsQuery.data?.items ?? []).map((v) => (
                    <tr key={v.id}>
                      <td className="px-2 py-1.5 font-medium">v{v.version_no}</td>
                      <td className="px-2 py-1.5 font-mono text-xs">{v.key_ref}</td>
                      <td className="px-2 py-1.5">
                        {v.strength_score != null ? `${v.strength_score}/4` : '—'}
                      </td>
                      <td className="px-2 py-1.5 text-xs">{v.created_at}</td>
                      {canRotate && item?.status === 'active' && (
                        <td className="px-2 py-1.5">
                          <button
                            type="button"
                            disabled={restoreVersionMut.isPending}
                            onClick={() => restoreVersionMut.mutate(v.version_no)}
                            className="rounded border px-2.5 py-1 text-xs font-medium hover:bg-slate-50"
                          >
                            Restore
                          </button>
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {canReadMeta && (
        <div className="space-y-3 rounded border border-slate-200 bg-white p-4">
          <h2 className="text-lg font-medium">Access Log</h2>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b bg-slate-50 text-xs uppercase text-slate-600">
                <tr>
                  <th className="px-2 py-1.5">Time</th>
                  <th className="px-2 py-1.5">Action</th>
                  <th className="px-2 py-1.5">Actor</th>
                  <th className="px-2 py-1.5">Justification</th>
                </tr>
              </thead>
              <tbody className="divide-y">
                {(logsQuery.data?.items ?? []).map((entry) => (
                  <tr key={entry.id}>
                    <td className="px-2 py-1.5 text-xs">{entry.occurred_at}</td>
                    <td className="px-2 py-1.5 font-medium">{entry.action}</td>
                    <td className="px-2 py-1.5 font-mono text-xs">{entry.actor_id}</td>
                    <td className="px-2 py-1.5">{entry.justification ?? '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="flex items-center justify-between text-sm">
            <button
              type="button"
              disabled={logOffset === 0}
              onClick={() => setLogOffset((prev) => Math.max(0, prev - LOG_PAGE_SIZE))}
              className="rounded border px-3 py-1 disabled:opacity-40"
            >
              Previous Logs
            </button>
            <button
              type="button"
              disabled={(logsQuery.data?.items.length ?? 0) < LOG_PAGE_SIZE}
              onClick={() => setLogOffset((prev) => prev + LOG_PAGE_SIZE)}
              className="rounded border px-3 py-1 disabled:opacity-40"
            >
              Next Logs
            </button>
          </div>
        </div>
      )}
    </section>
  )
}
