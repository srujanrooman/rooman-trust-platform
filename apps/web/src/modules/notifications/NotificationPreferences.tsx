/** Notification preferences page — per-kind delivery settings. */

import { useQuery, useMutation, useQueryClient, useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError } from '../../services/api'
import { useAuth } from '../../services/auth'
import { Alert, Badge, Button, Card, Input } from '../../shared/theme'
import { listPreferences, updatePreference, type Preference, type PreferenceUpdate } from './api'

export function NotificationPreferences() {
  const qc = useQueryClient()
  const [feedback, setFeedback] = useState<string | null>(null)
  const [feedbackTone, setFeedbackTone] = useState<'success' | 'danger'>('success')
  const [saving, setSaving] = useState(false)

  const query = useQuery({
    queryKey: ['notification-preferences'],
    queryFn: listPreferences,
  })

  const preferences: Preference[] = query.data ?? []
  const isLoading = query.isFetching
  const isError = query.isError
  const error = query.error as ApiError | null

  const updateMut = useMutation({
    mutationFn: ({ kind, body }: { kind: string; body: PreferenceUpdate }) =>
      updatePreference(kind, body),
    onSuccess: () => {
      setSaving(false)
      setFeedback('Preferences saved.')
      setFeedbackTone('success')
      void qc.invalidateQueries({ queryKey: ['notification-preferences'] })
    },
    onError: (err: unknown) => {
      setSaving(false)
      setFeedback(err instanceof ApiError ? err.message : 'Failed to save preferences.')
      setFeedbackTone('danger')
    },
  })

  const handleToggle = (kind: string, field: keyof PreferenceUpdate) => {
    const pref = preferences.find((p) => p.kind === kind)
    if (!pref) return
    setSaving(true)
    const next: PreferenceUpdate = { [field]: !pref[field] }
    updateMut.mutate({ kind, body: next })
    setFeedback(`Updating ${kind} ${field}…`)
    setFeedbackTone('success')
  }

  if (isError) {
    return (
      <Card padded>
        <Alert tone="danger">
          {error instanceof ApiError ? error.message : 'Failed to load preferences.'}
        </Alert>
      </Card>
    )
  }

  return (
    <div className="space-y-4">
      <Card padded>
        <h2 className="text-sm font-semibold text-[var(--color-ink)]">Notification Preferences</h2>
        <p className="text-xs text-[var(--color-ink-muted)]">
          Choose how you want to be notified for each type of event.{' '}
          <Link to="/notifications" className="text-[#2563eb] hover:underline ml-2">
            Back to inbox
          </Link>
        </p>
      </Card>

      {feedback && (
        <Alert tone={feedbackTone} className="mb-3">
          {feedback}
        </Alert>
      )}

      <Card padded>
        <h3 className="text-xs font-semibold text-[var(--color-ink-muted)] mb-4">Delivery preferences</h3>
        {preferences.length === 0 && (
          <p className="text-xs text-[var(--color-ink-muted)]">
            No preferences configured yet. Defaults apply.
          </p>
        )}
        <div className="space-y-3">
          {preferences.map((pref) => (
            <div key={pref.kind} className="flex items-center justify-between p-3 rounded-[var(--radius-field)] border border-[var(--color-border)] bg-[var(--color-surface)]">
              <div>
                <span className="text-sm font-medium text-[var(--color-ink)]">{pref.kind}</span>
                <p className="text-xs text-[var(--color-ink-muted)]">
                  {'in_app_enabled' in pref ? '' : ''}
                  {'email_enabled' in pref ? '' : ''}
                </p>
              </div>
              <div className="flex items-center gap-3">
                <span className="text-xs text-[var(--color-ink-muted)]">
                  {pref.enabled ? 'Enabled' : 'Disabled'}
                </span>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => handleToggle(pref.kind, 'enabled')}
                  disabled={saving || updateMut.isPending}
                >
                  {saving || updateMut.isPending ? '…' : 'Toggle'}
                </Button>
              </div>
            </div>
          ))}
          {preferences.length === 0 && (
            <div className="text-xs text-[var(--color-ink-muted)] italic">
              Configure preferences to control email and in-app delivery per notification kind.
            </div>
          )}
        </div>
      </Card>

      <div className="grid gap-4 md:grid-cols-2">
        {preferences.map((pref) => (
          <Card key={pref.kind} padded>
            <h4 className="text-xs font-semibold text-[var(--color-ink)] mb-3">
              {pref.kind}
            </h4>
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-sm text-[var(--color-ink)]">Enabled</span>
                <Badge tone={pref.enabled ? 'success' : 'neutral'}>
                  {pref.enabled ? 'On' : 'Off'}
                </Badge>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => handleToggle(pref.kind, 'enabled')}
                  disabled={saving || updateMut.isPending}
                >
                  {saving || updateMut.isPending ? '…' : 'Toggle'}
                </Button>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-sm text-[var(--color-ink)]">Email delivery</span>
                <Badge tone={pref.email_enabled ? 'success' : 'neutral'}>
                  {pref.email_enabled ? 'On' : 'Off'}
                </Badge>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => handleToggle(pref.kind, 'email_enabled')}
                  disabled={saving || updateMut.isPending}
                >
                  {saving || updateMut.isPending ? '…' : 'Toggle'}
                </Button>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-sm text-[var(--color-ink)]">In-app delivery</span>
                <Badge tone={pref.in_app_enabled ? 'success' : 'neutral'}>
                  {pref.in_app_enabled ? 'On' : 'Off'}
                </Badge>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => handleToggle(pref.kind, 'in_app_enabled')}
                  disabled={saving || updateMut.isPending}
                >
                  {saving || updateMut.isPending ? '…' : 'Toggle'}
                </Button>
              </div>
            </div>
          </Card>
        ))}
      </div>

      {saving && (
        <Alert tone="info">Saving preferences…</Alert>
      )}

      {feedback && !saving && (
        <Alert tone={feedbackTone}>{feedback}</Alert>
      )}
    </div>
  )
}
