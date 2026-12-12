import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { ApiError } from '../../services/api'
import { useAuth } from '../../services/auth'
import { Button, PageHeader, StatCard } from '../../shared/theme'
import {
  createDirectoryConnection,
  createScimToken,
  createVaultGroup,
  deleteDirectoryConnection,
  deleteVaultGroup,
  listDirectoryConnections,
  listDirectorySyncRuns,
  listProvisionedUsers,
  listScimTokens,
  listVaultGroups,
  revokeScimToken,
  rotateScimToken,
  syncDirectoryConnection,
} from './enterpriseApi'

const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

export function EnterpriseIdentityPage() {
  const { can } = useAuth()
  const qc = useQueryClient()

  const canRead = can('user.read')
  const canManage = can('user.manage')
  const canAssignRoles = can('role.assign')

  // SCIM Token state
  const [tokenName, setTokenName] = useState('')
  const [newRawToken, setNewRawToken] = useState<string | null>(null)

  // Directory Connection state
  const [dirName, setDirName] = useState('')
  const [dirProvider, setDirProvider] = useState('ldap')
  const [dirHost, setDirHost] = useState('')
  const [dirPort, setDirPort] = useState(636)
  const [dirBindDn, setDirBindDn] = useState('')
  const [dirBindPassword, setDirBindPassword] = useState('')
  const [dirBaseDn, setDirBaseDn] = useState('')
  const [dirVerifyTls, setDirVerifyTls] = useState(true)
  const [selectedDirId, setSelectedDirId] = useState<string | null>(null)

  // Group state
  const [groupName, setGroupName] = useState('')
  const [groupDesc, setGroupDesc] = useState('')
  const [groupRoles, setGroupRoles] = useState('employee')

  const tokensQ = useQuery({
    queryKey: ['enterprise-identity', 'scim-tokens'],
    queryFn: listScimTokens,
    enabled: canRead,
  })
  const usersQ = useQuery({
    queryKey: ['enterprise-identity', 'provisioned-users'],
    queryFn: listProvisionedUsers,
    enabled: canRead,
  })
  const dirsQ = useQuery({
    queryKey: ['enterprise-identity', 'directories'],
    queryFn: listDirectoryConnections,
    enabled: canRead,
  })
  const runsQ = useQuery({
    queryKey: ['enterprise-identity', 'directory-runs', selectedDirId],
    queryFn: () => listDirectorySyncRuns(selectedDirId!),
    enabled: Boolean(selectedDirId) && canRead,
  })
  const groupsQ = useQuery({
    queryKey: ['enterprise-identity', 'groups'],
    queryFn: listVaultGroups,
    enabled: canRead,
  })

  const createTokenMut = useMutation({
    mutationFn: () => createScimToken({ name: tokenName.trim() }),
    onSuccess: (res) => {
      setTokenName('')
      setNewRawToken(res.token ?? null)
      qc.invalidateQueries({ queryKey: ['enterprise-identity', 'scim-tokens'] })
    },
  })

  const rotateTokenMut = useMutation({
    mutationFn: (id: string) => rotateScimToken(id),
    onSuccess: (res) => {
      setNewRawToken(res.token ?? null)
      qc.invalidateQueries({ queryKey: ['enterprise-identity', 'scim-tokens'] })
    },
  })

  const revokeTokenMut = useMutation({
    mutationFn: (id: string) => revokeScimToken(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['enterprise-identity', 'scim-tokens'] }),
  })

  const createDirMut = useMutation({
    mutationFn: () =>
      createDirectoryConnection({
        name: dirName.trim(),
        provider_type: dirProvider,
        host: dirHost.trim(),
        port: dirPort,
        use_tls: dirProvider !== 'mock_directory',
        verify_tls_cert: dirVerifyTls,
        bind_dn: dirBindDn.trim(),
        bind_password: dirBindPassword,
        base_dn: dirBaseDn.trim(),
      }),
    onSuccess: (res) => {
      setDirName('')
      setDirHost('')
      setDirBindDn('')
      setDirBindPassword('')
      setDirBaseDn('')
      setSelectedDirId(res.id)
      qc.invalidateQueries({ queryKey: ['enterprise-identity', 'directories'] })
    },
  })

  const syncDirMut = useMutation({
    mutationFn: (id: string) => syncDirectoryConnection(id),
    onSuccess: (_, id) => {
      setSelectedDirId(id)
      qc.invalidateQueries({ queryKey: ['enterprise-identity', 'directories'] })
      qc.invalidateQueries({ queryKey: ['enterprise-identity', 'directory-runs', id] })
      qc.invalidateQueries({ queryKey: ['enterprise-identity', 'provisioned-users'] })
      qc.invalidateQueries({ queryKey: ['enterprise-identity', 'groups'] })
    },
  })

  const deleteDirMut = useMutation({
    mutationFn: (id: string) => deleteDirectoryConnection(id),
    onSuccess: () => {
      setSelectedDirId(null)
      qc.invalidateQueries({ queryKey: ['enterprise-identity', 'directories'] })
    },
  })

  const createGroupMut = useMutation({
    mutationFn: () =>
      createVaultGroup({
        name: groupName.trim(),
        description: groupDesc.trim() || null,
        role_keys: groupRoles
          .split(',')
          .map((s) => s.trim())
          .filter(Boolean),
      }),
    onSuccess: () => {
      setGroupName('')
      setGroupDesc('')
      qc.invalidateQueries({ queryKey: ['enterprise-identity', 'groups'] })
    },
  })

  const deleteGroupMut = useMutation({
    mutationFn: (id: string) => deleteVaultGroup(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['enterprise-identity', 'groups'] }),
  })

  if (!canRead) {
    return (
      <PageHeader
        eyebrow="Rooman Trust · Identity & Access"
        title="Enterprise Identity Administration"
        description="You do not have permission to view SCIM, directory sync, or Vault groups."
      />
    )
  }

  const tokens = tokensQ.data?.items ?? []
  const users = usersQ.data?.items ?? []
  const dirs = dirsQ.data?.items ?? []
  const runs = runsQ.data?.items ?? []
  const groups = groupsQ.data?.items ?? []

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Rooman Trust · Enterprise IAM"
        title="Enterprise Identity Administration"
        description="Manage SCIM 2.0 provisioning, encrypted LDAP/Active Directory synchronization, and Vault group access policies."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Link
              to="/vault"
              className="rounded-[var(--radius-pill)] border border-[var(--color-border-strong)] px-4 py-2 text-sm font-medium hover:bg-[var(--color-surface-subtle)]"
            >
              Back to Vault
            </Link>
            <Link
              to="/members"
              className="rounded-[var(--radius-pill)] border border-[var(--color-border-strong)] px-4 py-2 text-sm font-medium hover:bg-[var(--color-surface-subtle)]"
            >
              Members &amp; Roles
            </Link>
          </div>
        }
      />

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard
          label="Active SCIM Tokens"
          value={String(tokens.filter((t) => !t.revoked_at).length)}
        />
        <StatCard label="Provisioned Users" value={String(users.length)} />
        <StatCard label="Directory Connections" value={String(dirs.length)} />
        <StatCard label="Vault Groups" value={String(groups.length)} />
      </div>

      {newRawToken && (
        <div
          role="status"
          className="rounded-[var(--radius-md)] border border-[var(--color-warning)]/40 bg-[var(--color-warning)]/10 p-4 text-sm"
        >
          <div className="font-semibold text-[var(--color-ink)]">
            Copy your SCIM Bearer Token now — it will not be shown again:
          </div>
          <code className="mt-2 block break-all rounded bg-[var(--color-surface)] px-3 py-2 font-mono text-xs">
            {newRawToken}
          </code>
        </div>
      )}

      {/* SCIM 2.0 Provisioning */}
      <section className="rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-surface)] p-5 shadow-sm">
        <h2 className="text-base font-semibold text-[var(--color-ink)]">
          SCIM 2.0 Provisioning
        </h2>
        <p className="mt-1 text-xs text-[var(--color-ink-muted)]">
          SCIM Base URL: <code>/api/v1/scim/v2</code> · Supports Users, Groups, Filtering,
          PATCH, and Bulk Operations.
        </p>

        <div className="mt-4 grid grid-cols-1 gap-6 lg:grid-cols-2">
          <div>
            {tokens.length === 0 ? (
              <p className="text-sm text-[var(--color-ink-muted)]">No SCIM tokens issued.</p>
            ) : (
              <ul className="space-y-2">
                {tokens.map((t) => (
                  <li
                    key={t.id}
                    className="flex items-center justify-between gap-3 rounded-[var(--radius-md)] border border-[var(--color-border)] px-3 py-2 text-sm"
                  >
                    <div>
                      <div className="font-medium text-[var(--color-ink)]">
                        {t.name}{' '}
                        <span className="font-mono text-xs text-[var(--color-ink-muted)]">
                          ({t.token_prefix}…)
                        </span>
                      </div>
                      <div className="text-xs text-[var(--color-ink-muted)]">
                        {t.revoked_at ? 'Revoked' : 'Active'} · Scopes: {t.scopes.join(', ')}
                      </div>
                    </div>
                    {canManage && !t.revoked_at && (
                      <div className="flex gap-2">
                        <Button
                          variant="secondary"
                          onClick={() => rotateTokenMut.mutate(t.id)}
                          disabled={rotateTokenMut.isPending}
                        >
                          Rotate
                        </Button>
                        <Button
                          variant="secondary"
                          onClick={() => revokeTokenMut.mutate(t.id)}
                          disabled={revokeTokenMut.isPending}
                        >
                          Revoke
                        </Button>
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>

          {canManage && (
            <form
              onSubmit={(e: FormEvent) => {
                e.preventDefault()
                if (tokenName.trim()) createTokenMut.mutate()
              }}
              className="space-y-3 text-sm"
            >
              <label className="block">
                <span className="text-xs font-medium text-[var(--color-ink-muted)]">
                  New SCIM Token Name
                </span>
                <input
                  required
                  value={tokenName}
                  onChange={(e) => setTokenName(e.target.value)}
                  placeholder="e.g. Okta / Entra ID Production"
                  className="mt-1 w-full rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-2"
                />
              </label>
              {createTokenMut.isError && (
                <p className="text-xs text-[var(--color-danger)]">{errText(createTokenMut.error)}</p>
              )}
              <Button type="submit" disabled={createTokenMut.isPending || !tokenName.trim()}>
                {createTokenMut.isPending ? 'Issuing…' : 'Issue SCIM Token'}
              </Button>
            </form>
          )}
        </div>

        {users.length > 0 && (
          <div className="mt-6">
            <h3 className="text-sm font-medium text-[var(--color-ink)]">
              Provisioned Identity Mappings ({users.length})
            </h3>
            <div className="mt-2 overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b text-[var(--color-ink-muted)]">
                  <tr>
                    <th className="py-1.5 pr-3">User Name</th>
                    <th className="py-1.5 pr-3">Display Name</th>
                    <th className="py-1.5 pr-3">External ID</th>
                    <th className="py-1.5 pr-3">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {users.map((u) => (
                    <tr key={u.id}>
                      <td className="py-1.5 pr-3 font-medium">{u.user_name}</td>
                      <td className="py-1.5 pr-3">{u.display_name}</td>
                      <td className="py-1.5 pr-3 font-mono">{u.external_id}</td>
                      <td className="py-1.5 pr-3">{u.membership_status}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </section>

      {/* Directory Synchronization */}
      <section className="rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-surface)] p-5 shadow-sm">
        <h2 className="text-base font-semibold text-[var(--color-ink)]">
          Directory Synchronization (LDAP / Active Directory)
        </h2>
        <p className="mt-1 text-xs text-[var(--color-ink-muted)]">
          Bind credentials are envelope-encrypted at rest via Vault KMS and TLS is enforced.
        </p>

        <div className="mt-4 grid grid-cols-1 gap-6 lg:grid-cols-2">
          <div className="space-y-3">
            {dirs.length === 0 ? (
              <p className="text-sm text-[var(--color-ink-muted)]">
                No directory connections configured.
              </p>
            ) : (
              dirs.map((d) => (
                <div
                  key={d.id}
                  className="rounded-[var(--radius-md)] border border-[var(--color-border)] p-3 text-sm"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div>
                      <div className="font-medium text-[var(--color-ink)]">{d.name}</div>
                      <div className="text-xs text-[var(--color-ink-muted)]">
                        {d.provider_type} · {d.host}:{d.port} · TLS:{' '}
                        {d.use_tls ? 'on' : 'off'} · Last sync: {d.last_sync_status ?? 'never'}
                      </div>
                    </div>
                    <div className="flex gap-2">
                      <Button
                        variant="secondary"
                        onClick={() => setSelectedDirId(d.id)}
                      >
                        History
                      </Button>
                      {canManage && (
                        <>
                          <Button
                            onClick={() => syncDirMut.mutate(d.id)}
                            disabled={syncDirMut.isPending}
                          >
                            Sync Now
                          </Button>
                          <Button
                            variant="secondary"
                            onClick={() => deleteDirMut.mutate(d.id)}
                          >
                            Delete
                          </Button>
                        </>
                      )}
                    </div>
                  </div>
                </div>
              ))
            )}

            {selectedDirId && runs.length > 0 && (
              <div className="rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-surface-subtle)] p-3">
                <h3 className="text-xs font-semibold uppercase text-[var(--color-ink-muted)]">
                  Recent Sync Runs
                </h3>
                <ul className="mt-2 space-y-1.5 text-xs">
                  {runs.map((r) => (
                    <li key={r.id} className="flex flex-col gap-0.5 border-b pb-1 last:border-b-0">
                      <span>
                        <strong>{r.status}</strong> ({r.trigger_mode}) · +{r.users_created} / ~
                        {r.users_updated} / -{r.users_suspended} · Groups: {r.groups_synced}
                      </span>
                      {r.error_message && (
                        <span className="text-[var(--color-danger)]">{r.error_message}</span>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>

          {canManage && (
            <form
              onSubmit={(e: FormEvent) => {
                e.preventDefault()
                createDirMut.mutate()
              }}
              className="grid grid-cols-2 gap-3 text-sm"
            >
              <label className="col-span-2">
                <span className="text-xs font-medium text-[var(--color-ink-muted)]">
                  Connection Name
                </span>
                <input
                  required
                  value={dirName}
                  onChange={(e) => setDirName(e.target.value)}
                  placeholder="Corporate Active Directory"
                  className="mt-1 w-full rounded-[var(--radius-md)] border border-[var(--color-border)] px-3 py-1.5"
                />
              </label>
              <label>
                <span className="text-xs font-medium text-[var(--color-ink-muted)]">Provider</span>
                <select
                  value={dirProvider}
                  onChange={(e) => setDirProvider(e.target.value)}
                  className="mt-1 w-full rounded-[var(--radius-md)] border border-[var(--color-border)] px-3 py-1.5"
                >
                  <option value="ldap">LDAPS</option>
                  <option value="active_directory">Active Directory</option>
                  <option value="mock_directory">Mock Directory (Local)</option>
                </select>
              </label>
              <label>
                <span className="text-xs font-medium text-[var(--color-ink-muted)]">Port</span>
                <input
                  type="number"
                  value={dirPort}
                  onChange={(e) => setDirPort(Number(e.target.value))}
                  className="mt-1 w-full rounded-[var(--radius-md)] border border-[var(--color-border)] px-3 py-1.5"
                />
              </label>
              <label className="col-span-2">
                <span className="text-xs font-medium text-[var(--color-ink-muted)]">Host</span>
                <input
                  required
                  value={dirHost}
                  onChange={(e) => setDirHost(e.target.value)}
                  placeholder="ldaps.corp.internal"
                  className="mt-1 w-full rounded-[var(--radius-md)] border border-[var(--color-border)] px-3 py-1.5"
                />
              </label>
              <label>
                <span className="text-xs font-medium text-[var(--color-ink-muted)]">Bind DN</span>
                <input
                  required
                  value={dirBindDn}
                  onChange={(e) => setDirBindDn(e.target.value)}
                  placeholder="cn=svc-trust,dc=corp,dc=local"
                  className="mt-1 w-full rounded-[var(--radius-md)] border border-[var(--color-border)] px-3 py-1.5"
                />
              </label>
              <label>
                <span className="text-xs font-medium text-[var(--color-ink-muted)]">
                  Bind Password
                </span>
                <input
                  required
                  type="password"
                  value={dirBindPassword}
                  onChange={(e) => setDirBindPassword(e.target.value)}
                  className="mt-1 w-full rounded-[var(--radius-md)] border border-[var(--color-border)] px-3 py-1.5"
                />
              </label>
              <label className="col-span-2">
                <span className="text-xs font-medium text-[var(--color-ink-muted)]">Base DN</span>
                <input
                  required
                  value={dirBaseDn}
                  onChange={(e) => setDirBaseDn(e.target.value)}
                  placeholder="dc=corp,dc=local"
                  className="mt-1 w-full rounded-[var(--radius-md)] border border-[var(--color-border)] px-3 py-1.5"
                />
              </label>
              <label className="col-span-2 flex items-center gap-2 text-xs">
                <input
                  type="checkbox"
                  checked={dirVerifyTls}
                  onChange={(e) => setDirVerifyTls(e.target.checked)}
                />
                Verify TLS certificates (required in production)
              </label>
              {createDirMut.isError && (
                <p className="col-span-2 text-xs text-[var(--color-danger)]">
                  {errText(createDirMut.error)}
                </p>
              )}
              <div className="col-span-2">
                <Button type="submit" disabled={createDirMut.isPending}>
                  {createDirMut.isPending ? 'Encrypting & Saving…' : 'Add Directory Connection'}
                </Button>
              </div>
            </form>
          )}
        </div>
      </section>

      {/* Vault Groups & Access Policies */}
      <section className="rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-surface)] p-5 shadow-sm">
        <h2 className="text-base font-semibold text-[var(--color-ink)]">
          Vault Groups &amp; Access Policies
        </h2>
        <p className="mt-1 text-xs text-[var(--color-ink-muted)]">
          Group role mappings enforce privilege-escalation checks and preserve four-eyes reveal controls.
        </p>

        <div className="mt-4 grid grid-cols-1 gap-6 lg:grid-cols-2">
          <div className="space-y-2">
            {groups.length === 0 ? (
              <p className="text-sm text-[var(--color-ink-muted)]">No Vault groups created.</p>
            ) : (
              groups.map((g) => (
                <div
                  key={g.id}
                  className="flex items-center justify-between gap-3 rounded-[var(--radius-md)] border border-[var(--color-border)] px-3 py-2.5 text-sm"
                >
                  <div>
                    <div className="font-medium text-[var(--color-ink)]">
                      {g.name}{' '}
                      <span className="text-xs text-[var(--color-ink-muted)]">({g.source})</span>
                    </div>
                    <div className="text-xs text-[var(--color-ink-muted)]">
                      Roles: {g.role_keys.join(', ') || 'none'} · Members: {g.members.length} ·
                      Shares: {g.shares.length}
                    </div>
                  </div>
                  {canAssignRoles && (
                    <Button variant="secondary" onClick={() => deleteGroupMut.mutate(g.id)}>
                      Delete
                    </Button>
                  )}
                </div>
              ))
            )}
          </div>

          {canAssignRoles && (
            <form
              onSubmit={(e: FormEvent) => {
                e.preventDefault()
                if (groupName.trim()) createGroupMut.mutate()
              }}
              className="space-y-3 text-sm"
            >
              <label className="block">
                <span className="text-xs font-medium text-[var(--color-ink-muted)]">
                  Group Name
                </span>
                <input
                  required
                  value={groupName}
                  onChange={(e) => setGroupName(e.target.value)}
                  placeholder="e.g. Platform Security Engineers"
                  className="mt-1 w-full rounded-[var(--radius-md)] border border-[var(--color-border)] px-3 py-2"
                />
              </label>
              <label className="block">
                <span className="text-xs font-medium text-[var(--color-ink-muted)]">
                  Description
                </span>
                <input
                  value={groupDesc}
                  onChange={(e) => setGroupDesc(e.target.value)}
                  className="mt-1 w-full rounded-[var(--radius-md)] border border-[var(--color-border)] px-3 py-2"
                />
              </label>
              <label className="block">
                <span className="text-xs font-medium text-[var(--color-ink-muted)]">
                  Mapped Role Keys (comma-separated)
                </span>
                <input
                  value={groupRoles}
                  onChange={(e) => setGroupRoles(e.target.value)}
                  placeholder="employee, auditor"
                  className="mt-1 w-full rounded-[var(--radius-md)] border border-[var(--color-border)] px-3 py-2"
                />
              </label>
              {createGroupMut.isError && (
                <p className="text-xs text-[var(--color-danger)]">
                  {errText(createGroupMut.error)}
                </p>
              )}
              <Button type="submit" disabled={createGroupMut.isPending || !groupName.trim()}>
                {createGroupMut.isPending ? 'Creating…' : 'Create Vault Group'}
              </Button>
            </form>
          )}
        </div>
      </section>
    </div>
  )
}
