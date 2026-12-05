import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { apiFetch, ApiError, postJson } from '../../services/api'
import { useAuth } from '../../services/auth'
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
  key: string
  name: string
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
      <section>
        <h1 className="mb-2 text-2xl font-semibold">Team</h1>
        <p role="alert">You do not have permission to view team members.</p>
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
    <section>
      <h1 className="mb-4 text-2xl font-semibold">Team</h1>
      {error && (
        <p role="alert" className="mb-3 text-sm text-red-700">
          {message(error)}
        </p>
      )}

      {can('user.invite') && (
        <form
          onSubmit={submit}
          className="mb-6 flex flex-wrap items-end gap-3 rounded border bg-white p-4"
        >
          <label className="text-sm">
            <span className="mb-1 block font-medium">Invite by email</span>
            <input
              className="rounded border px-3 py-2"
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </label>
          <label className="text-sm">
            <span className="mb-1 block font-medium">Role</span>
            <select
              className="rounded border px-3 py-2"
              value={role}
              onChange={(e) => setRole(e.target.value)}
            >
              {roleOptions.map((r) => (
                <option key={r.key} value={r.key}>
                  {r.name}
                </option>
              ))}
            </select>
          </label>
          <button
            type="submit"
            disabled={invite.isPending}
            className="rounded bg-brand px-4 py-2 text-white"
          >
            Send invitation
          </button>
        </form>
      )}

      <table className="mb-8 w-full bg-white text-left text-sm">
        <caption className="mb-2 text-left font-medium">Members</caption>
        <thead>
          <tr>
            <th className="p-2">Name</th>
            <th className="p-2">Email</th>
            <th className="p-2">Role</th>
            <th className="p-2">Status</th>
            <th className="p-2" />
          </tr>
        </thead>
        <tbody>
          {members.data?.items.map((m) => (
            <tr key={m.membership_id} className="border-t">
              <td className="p-2">{m.display_name}</td>
              <td className="p-2">{m.email}</td>
              <td className="p-2">
                {can('role.assign') ? (
                  <select
                    aria-label={`Role for ${m.email}`}
                    value={m.roles[0] ?? ''}
                    onChange={(e) => setRoles.mutate({ id: m.membership_id, role: e.target.value })}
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
              </td>
              <td className="p-2">{m.status}</td>
              <td className="p-2">
                <div className="flex flex-wrap gap-2">
                  {can('user.manage') && (
                    <button
                      type="button"
                      className="underline"
                      onClick={() =>
                        setStatus.mutate({
                          id: m.membership_id,
                          status: m.status === 'active' ? 'suspended' : 'active',
                        })
                      }
                    >
                      {m.status === 'active' ? 'Suspend' : 'Reactivate'}
                    </button>
                  )}
                  {isPlatformAdmin && (
                    <button
                      type="button"
                      className="underline"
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
                  )}
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {isPlatformAdmin && vaultRoleAction && (
        <form
          onSubmit={(e) => {
            e.preventDefault()
            vaultRevealerMut.mutate()
          }}
          className="mb-8 space-y-2 rounded border border-amber-300 bg-amber-50 p-4"
        >
          <h2 className="text-base font-medium">
            {vaultRoleAction.mode === 'assign' ? 'Assign' : 'Revoke'} <code>vault_revealer</code>{' '}
            for {vaultRoleAction.email}
          </h2>
          <label className="block text-sm">
            <span>Platform Admin justification (min 10 characters)</span>
            <input
              required
              minLength={10}
              maxLength={500}
              value={vaultJust}
              onChange={(e) => setVaultJust(e.target.value)}
              className="mt-1 w-full rounded border bg-white px-2 py-1"
            />
          </label>
          <div className="flex gap-2">
            <button type="submit" className="rounded bg-slate-900 px-3 py-1 text-sm text-white">
              {vaultRoleAction.mode === 'assign' ? 'Confirm Assign' : 'Confirm Revoke'}
            </button>
            <button
              type="button"
              onClick={() => {
                setVaultRoleAction(null)
                setVaultJust('')
              }}
              className="rounded border bg-white px-3 py-1 text-sm"
            >
              Cancel
            </button>
          </div>
        </form>
      )}

      <table className="w-full bg-white text-left text-sm">
        <caption className="mb-2 text-left font-medium">Invitations</caption>
        <tbody>
          {invitations.data?.items.map((i) => (
            <tr key={i.id} className="border-t">
              <td className="p-2">{i.email}</td>
              <td className="p-2">{i.roles.join(', ')}</td>
              <td className="p-2">{i.status}</td>
              <td className="p-2">
                {i.status === 'pending' && can('user.invite') && (
                  <button
                    type="button"
                    className="underline"
                    onClick={() =>
                      void apiFetch(`/api/v1/invitations/${i.id}`, { method: 'DELETE' }).then(
                        refresh,
                      )
                    }
                  >
                    Revoke
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}
