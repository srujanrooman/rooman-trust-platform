import { useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { ApiError, apiFetch, postJson } from '../../services/api'
import { useOptionalAuth } from '../../services/auth'
import { Alert, Badge, Button, Card, Input, PageHeader } from '../../shared/theme'
import {
  deleteWebauthnCredential,
  disableTotp,
  enrollTotp,
  getMfaStatus,
  listSessions,
  revokeOtherSessions,
  revokeSession,
  verifyTotp,
} from './api'

const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

export function SecuritySettingsPage() {
  const auth = useOptionalAuth()
  const state = auth?.state ?? { status: 'anonymous' as const }
  const qc = useQueryClient()
  const mfaQuery = useQuery({ queryKey: ['mfa-status'], queryFn: getMfaStatus })
  const sessionsQuery = useQuery({ queryKey: ['auth-sessions'], queryFn: listSessions })
  const [displayName, setDisplayName] = useState(
    state.status === 'authenticated' ? state.me.user.display_name : '',
  )
  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [profileMsg, setProfileMsg] = useState<string | null>(null)

  const updateProfileMut = useMutation({
    mutationFn: () =>
      apiFetch('/api/v1/auth/me', {
        method: 'PATCH',
        body: JSON.stringify({ display_name: displayName }),
      }),
    onSuccess: async () => {
      if (auth) await auth.refreshMe()
      setProfileMsg('Profile updated.')
    },
  })

  const changePasswordMut = useMutation({
    mutationFn: () =>
      postJson('/api/v1/auth/change-password', {
        current_password: currentPassword,
        new_password: newPassword,
        revoke_other_sessions: true,
      }),
    onSuccess: () => {
      setCurrentPassword('')
      setNewPassword('')
      setProfileMsg('Password changed and other sessions revoked.')
      void qc.invalidateQueries({ queryKey: ['auth-sessions'] })
    },
  })

  const [enrollData, setEnrollData] = useState<{
    secret: string
    otpauth_uri: string
    qr_svg: string
  } | null>(null)
  const [totpCode, setTotpCode] = useState('')
  const [disableCode, setDisableCode] = useState('')
  const [recoveryCodes, setRecoveryCodes] = useState<string[] | null>(null)
  const [feedback, setFeedback] = useState<string | null>(null)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  const enrollMut = useMutation({
    mutationFn: enrollTotp,
    onSuccess: (res) => {
      setErrorMsg(null)
      setEnrollData(res)
    },
    onError: (e) => setErrorMsg(errText(e)),
  })

  const verifyMut = useMutation({
    mutationFn: () => verifyTotp(totpCode.trim()),
    onSuccess: (res) => {
      setErrorMsg(null)
      setEnrollData(null)
      setTotpCode('')
      setRecoveryCodes(res.recovery_codes)
      setFeedback('TOTP multi-factor authentication enabled.')
      void qc.invalidateQueries({ queryKey: ['mfa-status'] })
    },
    onError: (e) => setErrorMsg(errText(e)),
  })

  const disableMut = useMutation({
    mutationFn: () => disableTotp({ code: disableCode.trim() }),
    onSuccess: () => {
      setErrorMsg(null)
      setDisableCode('')
      setRecoveryCodes(null)
      setFeedback('TOTP multi-factor authentication disabled.')
      void qc.invalidateQueries({ queryKey: ['mfa-status'] })
    },
    onError: (e) => setErrorMsg(errText(e)),
  })

  const deleteCredMut = useMutation({
    mutationFn: (id: string) => deleteWebauthnCredential(id),
    onSuccess: () => {
      setFeedback('Security key removed.')
      void qc.invalidateQueries({ queryKey: ['mfa-status'] })
    },
    onError: (e) => setErrorMsg(errText(e)),
  })

  const revokeSessMut = useMutation({
    mutationFn: (id: string) => revokeSession(id),
    onSuccess: () => {
      setFeedback('Session revoked.')
      void qc.invalidateQueries({ queryKey: ['auth-sessions'] })
    },
    onError: (e) => setErrorMsg(errText(e)),
  })

  const revokeOthersMut = useMutation({
    mutationFn: revokeOtherSessions,
    onSuccess: (res) => {
      setFeedback(`Revoked ${res.revoked_count} other active session(s).`)
      void qc.invalidateQueries({ queryKey: ['auth-sessions'] })
    },
    onError: (e) => setErrorMsg(errText(e)),
  })

  const status = mfaQuery.data

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Rooman Trust · Security"
        title="Security, MFA & Active Sessions"
        description="Manage TOTP authenticator apps, FIDO2/WebAuthn hardware keys, recovery codes, and active sessions."
        actions={
          <Link
            to="/vault"
            className="rounded-[var(--radius-pill)] border border-[var(--color-border-strong)] px-4 py-2 text-sm font-medium hover:bg-[var(--color-surface-subtle)]"
          >
            Back to Vault
          </Link>
        }
      />

      {feedback && (
        <div
          role="status"
          className="rounded border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-900"
        >
          {feedback}
        </div>
      )}
      {errorMsg && (
        <div
          role="alert"
          className="rounded border border-red-200 bg-red-50 p-3 text-sm text-red-800"
        >
          {errorMsg}
        </div>
      )}

      <Card className="space-y-4 p-5">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-lg font-semibold">Authenticator App (TOTP)</h2>
            <p className="text-sm text-slate-600">
              Protect sign-in and Vault secret reveals with RFC 6238 6-digit TOTP codes.
            </p>
          </div>
          <Badge tone={status?.totp_enabled ? 'success' : 'neutral'}>
            {status?.totp_enabled ? 'Enabled' : 'Not enabled'}
          </Badge>
        </div>

        {!status?.totp_enabled && !enrollData && (
          <Button type="button" onClick={() => enrollMut.mutate()} disabled={enrollMut.isPending}>
            Enroll Authenticator App
          </Button>
        )}

        {enrollData && (
          <form
            onSubmit={(e: FormEvent) => {
              e.preventDefault()
              verifyMut.mutate()
            }}
            className="space-y-3 rounded border border-slate-200 bg-slate-50 p-4"
          >
            <div
              className="inline-block rounded bg-white p-2 border"
              dangerouslySetInnerHTML={{ __html: enrollData.qr_svg }}
            />
            <p className="text-xs text-slate-700">
              Manual secret: <code className="font-mono">{enrollData.secret}</code>
            </p>
            <div className="flex flex-wrap items-center gap-2">
              <input
                aria-label="6-digit TOTP code"
                value={totpCode}
                onChange={(e) => setTotpCode(e.target.value)}
                placeholder="123456"
                className="rounded border border-slate-300 px-3 py-2 text-sm"
              />
              <Button type="submit" disabled={verifyMut.isPending}>
                Verify & Enable TOTP
              </Button>
            </div>
          </form>
        )}

        {recoveryCodes && (
          <div
            role="status"
            className="rounded border border-amber-300 bg-amber-50 p-4 text-xs space-y-2"
          >
            <p className="font-semibold text-amber-900">
              Save these single-use recovery codes now — they will not be shown again:
            </p>
            <div className="grid grid-cols-2 gap-1 font-mono sm:grid-cols-5">
              {recoveryCodes.map((c) => (
                <span key={c}>{c}</span>
              ))}
            </div>
          </div>
        )}

        {status?.totp_enabled && (
          <div className="flex flex-wrap items-center gap-3 pt-2">
            <span className="text-xs text-slate-600">
              Recovery codes remaining: <strong>{status.recovery_codes_remaining}</strong>
            </span>
            <input
              aria-label="Current TOTP code to disable"
              value={disableCode}
              onChange={(e) => setDisableCode(e.target.value)}
              placeholder="Current TOTP code"
              className="rounded border border-slate-300 px-3 py-1.5 text-sm"
            />
            <Button
              type="button"
              variant="secondary"
              onClick={() => disableMut.mutate()}
              disabled={!disableCode.trim() || disableMut.isPending}
            >
              Disable TOTP
            </Button>
          </div>
        )}
      </Card>

      <Card className="space-y-3 p-5">
        <h2 className="text-lg font-semibold">Hardware Security Keys (WebAuthn / FIDO2)</h2>
        {(status?.webauthn_credentials ?? []).length === 0 ? (
          <p className="text-sm text-slate-600">No security keys registered yet.</p>
        ) : (
          <ul className="divide-y divide-slate-200 text-sm">
            {(status?.webauthn_credentials ?? []).map((c) => (
              <li key={c.id} className="flex items-center justify-between py-2">
                <div>
                  <span className="font-medium">{c.label}</span>{' '}
                  <span className="text-xs text-slate-500">
                    ({c.alg}, sign count {c.sign_count})
                  </span>
                </div>
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => deleteCredMut.mutate(c.id)}
                >
                  Remove
                </Button>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card className="space-y-3 p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-lg font-semibold">Active & Recent Sessions</h2>
          <Button
            type="button"
            variant="secondary"
            onClick={() => revokeOthersMut.mutate()}
            disabled={revokeOthersMut.isPending}
          >
            Revoke Other Sessions
          </Button>
        </div>
        <ul className="divide-y divide-slate-200 text-sm">
          {(sessionsQuery.data?.items ?? []).map((s) => (
            <li key={s.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <div>
                <span className="font-medium">{s.auth_method}</span>{' '}
                {s.is_current && <Badge tone="info">Current</Badge>}{' '}
                <Badge tone={s.revoked_at ? 'neutral' : 'success'}>
                  {s.revoked_at ? 'Revoked' : 'Active'}
                </Badge>
                <p className="text-xs text-slate-500">
                  Last used: {new Date(s.last_used_at).toLocaleString()}
                </p>
              </div>
              {!s.revoked_at && !s.is_current && (
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => revokeSessMut.mutate(s.id)}
                >
                  Revoke
                </Button>
              )}
            </li>
          ))}
        </ul>
      </Card>

      <Card>
        <h2 className="text-lg font-medium mb-3">Profile &amp; Password</h2>
        {profileMsg && (
          <Alert tone="success" className="mb-3">
            {profileMsg}
          </Alert>
        )}
        {(updateProfileMut.error || changePasswordMut.error) && (
          <Alert tone="danger" className="mb-3">
            {errText(updateProfileMut.error || changePasswordMut.error)}
          </Alert>
        )}
        <div className="grid gap-6 md:grid-cols-2">
          <form
            className="space-y-3"
            onSubmit={(e) => {
              e.preventDefault()
              setProfileMsg(null)
              updateProfileMut.mutate()
            }}
          >
            <Input
              label="Display Name"
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              required
            />
            <Button type="submit" variant="secondary" disabled={updateProfileMut.isPending}>
              Update Profile
            </Button>
          </form>

          <form
            className="space-y-3"
            onSubmit={(e) => {
              e.preventDefault()
              setProfileMsg(null)
              changePasswordMut.mutate()
            }}
          >
            <Input
              label="Current Password"
              type="password"
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
              required
            />
            <Input
              label="New Password (min 12 chars)"
              type="password"
              minLength={12}
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              required
            />
            <Button type="submit" disabled={changePasswordMut.isPending}>
              Change Password
            </Button>
          </form>
        </div>
      </Card>
    </div>
  )
}
