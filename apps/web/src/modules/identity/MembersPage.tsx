import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { apiFetch, ApiError, postJson } from '../../services/api'
import { useAuth } from '../../services/auth'
import {
  Alert,
  Badge,
  Button,
  Card,
  Input,
  Modal,
  Select,
  Table,
  TableContainer,
  Td,
  Th,
} from '../../shared/theme'
import { assignVaultRevealer, revokeVaultRevealer } from '../vault/api'

interface Member {
  membership_id: string
  email: string
  display_name: string
  status: string
  roles: string[]
}
interface Invitation {
  id: string
  email: string
  roles: string[]
  status: string
  expires_at: string
}
interface Role {
  id?: string
  key: string
  name: string
  is_system?: boolean
  permissions?: string[]
}
interface PermissionItem {
  key: string
  description: string
}

const message = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

export function MembersPage() {
  const { state, can } = useAuth()
  const isPlatformAdmin = state.status === 'authenticated' && state.me.is_platform_admin
  const tenantId = state.status === 'authenticated' ? state.me.tenant.id : ''
  const qc = useQueryClient()
  const members = useQuery({
    queryKey: ['members'],
    queryFn: () => apiFetch<{ items: Member[] }>('/api/v1/members'),
    enabled: can('user.read'),
  })
  const invitations = useQuery({
    queryKey: ['invitations'],
    queryFn: () => apiFetch<{ items: Invitation[] }>('/api/v1/invitations'),
    enabled: can('user.read'),
  })
  const roles = useQuery({
    queryKey: ['roles'],
    queryFn: () => apiFetch<{ items: Role[] }>('/api/v1/roles'),
    enabled: can('role.read'),
  })
  const permissionsQuery = useQuery({
    queryKey: ['permissions'],
    queryFn: () => apiFetch<{ items: PermissionItem[] }>('/api/v1/permissions'),
    enabled: can('role.read'),
  })
  const [customRoleKey, setCustomRoleKey] = useState('')
  const [customRoleName, setCustomRoleName] = useState('')
  const [customRolePerms, setCustomRolePerms] = useState<string[]>(['vendor.read'])
  const createCustomRole = useMutation({
    mutationFn: () =>
      postJson('/api/v1/roles', {
        key: customRoleKey,
        name: customRoleName,
        permissions: customRolePerms,
      }),
    onSuccess: () => {
      setCustomRoleKey('')
      setCustomRoleName('')
      void qc.invalidateQueries({ queryKey: ['roles'] })
    },
  })
  const deleteCustomRole = useMutation({
    mutationFn: (id: string) => apiFetch(`/api/v1/roles/${id}`, { method: 'DELETE' }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['roles'] }),
  })
  const [email, setEmail] = useState('')
  const [role, setRole] = useState('employee')
  const [vaultRoleAction, setVaultRoleAction] = useState<{
    membershipId: string
    email: string
    mode: 'assign' | 'revoke'
  } | null>(null)
  const [vaultJust, setVaultJust] = useState('')

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['members'] })
    void qc.invalidateQueries({ queryKey: ['invitations'] })
  }
  const invite = useMutation({
    mutationFn: () => postJson('/api/v1/invitations', { email, role_keys: [role] }),
    onSuccess: () => {
      setEmail('')
      refresh()
    },
  })
  const setRoles = useMutation({
    mutationFn: (v: { id: string; role: string }) =>
      apiFetch(`/api/v1/members/${v.id}/roles`, {
        method: 'PUT',
        body: JSON.stringify({ role_keys: [v.role] }),
      }),
    onSuccess: refresh,
  })
  const setStatus = useMutation({
    mutationFn: (v: { id: string; status: string }) =>
      apiFetch(`/api/v1/members/${v.id}/status`, {
        method: 'PUT',
        body: JSON.stringify({ status: v.status }),
      }),
    onSuccess: refresh,
  })
  const vaultRevealerMut = useMutation({
    mutationFn: async (): Promise<void> => {
      if (!vaultRoleAction) throw new Error('no target')
      if (vaultRoleAction.mode === 'assign') {
        await assignVaultRevealer(tenantId, vaultRoleAction.membershipId, vaultJust.trim())
      } else {
        await revokeVaultRevealer(tenantId, vaultRoleAction.membershipId, vaultJust.trim())
      }
    },
    onSuccess: () => {
      setVaultRoleAction(null)
      setVaultJust('')
      refresh()
    },
  })

  if (!can('user.read')) {
    return (
      <section className="mx-auto max-w-5xl space-y-4">
        <h1 className="text-2xl font-semibold text-[var(--color-ink)]">Team</h1>
        <Alert tone="danger">You do not have permission to view team members.</Alert>
      </section>
    )
  }

  const submit = (e: FormEvent) => {
    e.preventDefault()
    invite.mutate()
  }
  const error =
    invite.error ?? setRoles.error ?? setStatus.error ?? vaultRevealerMut.error ?? members.error
  const roleOptions = roles.data?.items ?? [{ key: 'employee', name: 'Employee' }]

  return (
    <section className="mx-auto max-w-5xl space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-[var(--color-ink)]">Team</h1>
        <p className="mt-1 text-sm text-[var(--color-ink-muted)]">
          Manage organization members, invitations, and role assignments.
        </p>
      </div>

      {error ? <Alert tone="danger">{message(error)}</Alert> : null}

      {can('user.invite') ? (
        <Card>
          <form onSubmit={submit} className="grid grid-cols-1 items-end gap-4 sm:grid-cols-3">
            <Input
              label="Invite by email"
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
            <Select label="Role" value={role} onChange={(e) => setRole(e.target.value)}>
              {roleOptions.map((r) => (
                <option key={r.key} value={r.key}>
                  {r.name}
                </option>
              ))}
            </Select>
            <div>
              <Button type="submit" disabled={invite.isPending} className="w-full sm:w-auto">
                Send invitation
              </Button>
            </div>
          </form>
        </Card>
      ) : null}

      <div className="space-y-2">
        <TableContainer>
          <Table>
            <caption className="px-4 pt-4 pb-2 text-left text-base font-semibold text-[var(--color-ink)]">
              Members
            </caption>
            <thead>
              <tr>
                <Th>Name</Th>
                <Th>Email</Th>
                <Th>Role</Th>
                <Th>Status</Th>
                <Th>Actions</Th>
              </tr>
            </thead>
            <tbody>
              {members.data?.items.map((m) => (
                <tr key={m.membership_id} className="hover:bg-[var(--color-surface)]">
                  <Td className="font-medium">{m.display_name}</Td>
                  <Td>{m.email}</Td>
                  <Td>
                    {can('role.assign') ? (
                      <select
                        aria-label={`Role for ${m.email}`}
                        className="rounded-[var(--radius-control)] border border-[var(--color-border-strong)] bg-[var(--color-surface-elevated)] px-2.5 py-1.5 text-sm text-[var(--color-ink)]"
                        value={m.roles[0] ?? ''}
                        onChange={(e) =>
                          setRoles.mutate({ id: m.membership_id, role: e.target.value })
                        }
                      >
                        {roleOptions.map((r) => (
                          <option key={r.key} value={r.key}>
                            {r.name}
                          </option>
                        ))}
                      </select>
                    ) : (
                      m.roles.join(', ')
                    )}
                  </Td>
                  <Td>
                    <Badge tone={m.status === 'active' ? 'success' : 'warning'}>{m.status}</Badge>
                  </Td>
                  <Td>
                    <div className="flex flex-wrap gap-3">
                      {can('user.manage') ? (
                        <button
                          type="button"
                          className="text-sm font-medium text-[var(--color-link)] underline"
                          onClick={() =>
                            setStatus.mutate({
                              id: m.membership_id,
                              status: m.status === 'active' ? 'suspended' : 'active',
                            })
                          }
                        >
                          {m.status === 'active' ? 'Suspend' : 'Reactivate'}
                        </button>
                      ) : null}
                      {isPlatformAdmin ? (
                        <button
                          type="button"
                          className="text-sm font-medium text-[var(--color-link)] underline"
                          onClick={() => {
                            setVaultJust('')
                            setVaultRoleAction({
                              membershipId: m.membership_id,
                              email: m.email,
                              mode: m.roles.includes('vault_revealer') ? 'revoke' : 'assign',
                            })
                          }}
                        >
                          {m.roles.includes('vault_revealer')
                            ? 'Revoke Vault Revealer'
                            : 'Assign Vault Revealer'}
                        </button>
                      ) : null}
                    </div>
                  </Td>
                </tr>
              ))}
            </tbody>
          </Table>
        </TableContainer>
      </div>

      <Modal
        open={Boolean(isPlatformAdmin && vaultRoleAction)}
        title={
          vaultRoleAction
            ? `${vaultRoleAction.mode === 'assign' ? 'Assign' : 'Revoke'} vault_revealer for ${vaultRoleAction.email}`
            : 'Vault Revealer'
        }
        onClose={() => {
          setVaultRoleAction(null)
          setVaultJust('')
        }}
      >
        {vaultRoleAction ? (
          <form
            onSubmit={(e) => {
              e.preventDefault()
              vaultRevealerMut.mutate()
            }}
            className="space-y-4"
          >
            <Alert tone="warning">
              Platform Admin action: updating <code>vault_revealer</code> requires a documented
              justification and is audit-logged.
            </Alert>
            <Input
              label="Platform Admin justification (min 10 characters)"
              required
              minLength={10}
              maxLength={500}
              value={vaultJust}
              onChange={(e) => setVaultJust(e.target.value)}
            />
            <div className="flex justify-end gap-2">
              <Button
                variant="secondary"
                onClick={() => {
                  setVaultRoleAction(null)
                  setVaultJust('')
                }}
              >
                Cancel
              </Button>
              <Button
                type="submit"
                variant={vaultRoleAction.mode === 'revoke' ? 'danger' : 'primary'}
                disabled={vaultRevealerMut.isPending}
              >
                {vaultRoleAction.mode === 'assign' ? 'Confirm Assign' : 'Confirm Revoke'}
              </Button>
            </div>
          </form>
        ) : null}
      </Modal>

      <TableContainer>
        <Table>
          <caption className="px-4 pt-4 pb-2 text-left text-base font-semibold text-[var(--color-ink)]">
            Invitations
          </caption>
          <thead>
            <tr>
              <Th>Email</Th>
              <Th>Roles</Th>
              <Th>Status</Th>
              <Th>Actions</Th>
            </tr>
          </thead>
          <tbody>
            {invitations.data?.items.map((i) => (
              <tr key={i.id} className="hover:bg-[var(--color-surface)]">
                <Td className="font-medium">{i.email}</Td>
                <Td>{i.roles.join(', ')}</Td>
                <Td>
                  <Badge tone={i.status === 'pending' ? 'info' : 'neutral'}>{i.status}</Badge>
                </Td>
                <Td>
                  {i.status === 'pending' && can('user.invite') ? (
                    <button
                      type="button"
                      className="text-sm font-medium text-[var(--color-danger-fg)] underline"
                      onClick={() =>
                        void apiFetch(`/api/v1/invitations/${i.id}`, { method: 'DELETE' }).then(
                          refresh,
                        )
                      }
                    >
                      Revoke
                    </button>
                  ) : null}
                </Td>
              </tr>
            ))}
          </tbody>
        </Table>
      </TableContainer>

      {can('role.read') && (
        <Card className="mt-6">
          <h2 className="mb-3 text-base font-semibold text-[var(--color-ink)]">
            Roles &amp; Custom RBAC
          </h2>
          {createCustomRole.error && (
            <Alert tone="danger" className="mb-3">
              {message(createCustomRole.error)}
            </Alert>
          )}
          <div className="mb-4 space-y-2">
            {roles.data?.items.map((r) => (
              <div
                key={r.key}
                className="flex flex-wrap items-center justify-between gap-2 rounded border border-[var(--color-border)] p-2.5 text-sm"
              >
                <div>
                  <span className="font-medium">{r.name}</span>{' '}
                  <span className="font-mono text-xs text-[var(--color-ink-muted)]">({r.key})</span>{' '}
                  <Badge tone={r.is_system === false ? 'info' : 'neutral'}>
                    {r.is_system === false ? 'Custom' : 'System'}
                  </Badge>
                </div>
                {r.is_system === false && r.id && can('role.assign') && (
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={() => deleteCustomRole.mutate(r.id!)}
                  >
                    Delete
                  </Button>
                )}
              </div>
            ))}
          </div>

          {can('role.assign') && (
            <form
              className="grid gap-3 border-t border-[var(--color-border)] pt-4 md:grid-cols-3"
              onSubmit={(e) => {
                e.preventDefault()
                createCustomRole.mutate()
              }}
            >
              <Input
                label="Custom Role Key"
                placeholder="e.g. security_auditor"
                value={customRoleKey}
                onChange={(e) => setCustomRoleKey(e.target.value)}
                required
              />
              <Input
                label="Display Name"
                placeholder="Security Auditor"
                value={customRoleName}
                onChange={(e) => setCustomRoleName(e.target.value)}
                required
              />
              <div>
                <label className="mb-1 block text-xs font-medium text-[var(--color-ink-muted)]">
                  Permissions ({customRolePerms.length} selected)
                </label>
                <select
                  multiple
                  className="h-24 w-full rounded-[var(--radius-input)] border border-[var(--color-border)] bg-[var(--color-surface)] p-1 text-xs"
                  value={customRolePerms}
                  onChange={(e) =>
                    setCustomRolePerms(Array.from(e.target.selectedOptions, (o) => o.value))
                  }
                >
                  {permissionsQuery.data?.items.map((pm) => (
                    <option key={pm.key} value={pm.key}>
                      {pm.key}
                    </option>
                  ))}
                </select>
              </div>
              <div className="md:col-span-3">
                <Button type="submit" disabled={createCustomRole.isPending}>
                  Create Custom Role
                </Button>
              </div>
            </form>
          )}
        </Card>
      )}
    </section>
  )
}
