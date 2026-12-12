import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { ApiError } from '../../services/api'
import { useAuth } from '../../services/auth'
import { Button, PageHeader, StatCard } from '../../shared/theme'
import {
  assessVaultPassword,
  createVaultPolicy,
  generateVaultPassword,
  getVaultHealth,
  listVaultPolicies,
  sendVaultReminders,
} from './api'

const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

export function VaultHealthPage() {
  const { can } = useAuth()
  const qc = useQueryClient()

  const canReadMeta = can('vault.item.read_meta') || can('vault.item.create')
  const canCreatePolicy = can('vault.item.create') || can('vault.item.grant')

  const healthQ = useQuery({
    queryKey: ['vault', 'health'],
    queryFn: getVaultHealth,
    enabled: canReadMeta,
  })

  const policiesQ = useQuery({
    queryKey: ['vault', 'policies'],
    queryFn: listVaultPolicies,
    enabled: canReadMeta,
  })

  const remindersMut = useMutation({
    mutationFn: sendVaultReminders,
    onSuccess: () => qc.invalidateQueries({ queryKey: ['vault', 'health'] }),
  })

  // Password generator state
  const [genLength, setGenLength] = useState(18)
  const [genUpper, setGenUpper] = useState(true)
  const [genLower, setGenLower] = useState(true)
  const [genDigits, setGenDigits] = useState(true)
  const [genSymbols, setGenSymbols] = useState(true)
  const [excludeAmbiguous, setExcludeAmbiguous] = useState(true)
  const [copied, setCopied] = useState(false)

  const genMut = useMutation({
    mutationFn: () =>
      generateVaultPassword({
        length: genLength,
        include_upper: genUpper,
        include_lower: genLower,
        include_digits: genDigits,
        include_symbols: genSymbols,
        exclude_ambiguous: excludeAmbiguous,
      }),
    onSuccess: () => setCopied(false),
  })

  // Password assessor state
  const [checkSecret, setCheckSecret] = useState('')
  const assessMut = useMutation({
    mutationFn: (secret: string) =>
      assessVaultPassword({ secret_value: secret, allow_external_hibp: false }),
  })

  // Policy form state
  const [policyName, setPolicyName] = useState('')
  const [minLength, setMinLength] = useState(14)
  const [requireUpper, setRequireUpper] = useState(true)
  const [requireLower, setRequireLower] = useState(true)
  const [requireDigit, setRequireDigit] = useState(true)
  const [requireSymbol, setRequireSymbol] = useState(true)
  const [maxAgeDays, setMaxAgeDays] = useState('90')
  const [disallowReuse, setDisallowReuse] = useState(true)
  const [isDefault, setIsDefault] = useState(false)

  const policyMut = useMutation({
    mutationFn: () =>
      createVaultPolicy({
        name: policyName.trim(),
        min_length: minLength,
        require_upper: requireUpper,
        require_lower: requireLower,
        require_digit: requireDigit,
        require_symbol: requireSymbol,
        max_age_days: maxAgeDays.trim() ? Number(maxAgeDays) : null,
        disallow_reuse: disallowReuse,
        is_default: isDefault,
      }),
    onSuccess: () => {
      setPolicyName('')
      qc.invalidateQueries({ queryKey: ['vault', 'policies'] })
    },
  })

  function handlePolicySubmit(e: FormEvent) {
    e.preventDefault()
    if (!policyName.trim()) return
    policyMut.mutate()
  }

  function handleCopyGenerated() {
    if (!genMut.data?.password) return
    navigator.clipboard?.writeText(genMut.data.password)
    setCopied(true)
  }

  if (!canReadMeta) {
    return (
      <div className="space-y-4">
        <PageHeader
          eyebrow="Rooman Trust · Vault"
          title="Credential Health & Policies"
          description="You do not have permission to view Vault credential health."
        />
      </div>
    )
  }

  const health = healthQ.data
  const policies = policiesQ.data?.items ?? []

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Rooman Trust · Credential Governance"
        title="Credential Health & Policies"
        description="Monitor weak, reused, breached, and aging credentials without exposing plaintext secrets."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Link
              to="/vault"
              className="rounded-[var(--radius-pill)] border border-[var(--color-border-strong)] px-4 py-2 text-sm font-medium hover:bg-[var(--color-surface-subtle)]"
            >
              Back to Vault
            </Link>
            {canCreatePolicy && (
              <Button
                variant="secondary"
                onClick={() => remindersMut.mutate()}
                disabled={remindersMut.isPending}
              >
                {remindersMut.isPending ? 'Sending…' : 'Send Renewal Reminders'}
              </Button>
            )}
          </div>
        }
      />

      {remindersMut.isSuccess && (
        <div className="rounded-[var(--radius-md)] border border-[var(--color-success)]/30 bg-[var(--color-success)]/10 px-4 py-3 text-sm text-[var(--color-ink)]">
          Dispatched {remindersMut.data.reminded_count} renewal reminder notification(s).
        </div>
      )}

      {healthQ.isLoading && (
        <div className="text-sm text-[var(--color-ink-muted)]">Loading credential health…</div>
      )}
      {healthQ.isError && (
        <div className="rounded-[var(--radius-md)] border border-[var(--color-danger)]/30 bg-[var(--color-danger)]/10 px-4 py-3 text-sm text-[var(--color-danger)]">
          {errText(healthQ.error)}
        </div>
      )}

      {health && (
        <>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-5">
            <StatCard
              label="Health Score"
              value={`${health.health_score}%`}
              hint={`${health.total_active} active secret(s)`}
            />
            <StatCard label="Weak Secrets" value={String(health.weak_count)} />
            <StatCard label="Reused Secrets" value={String(health.reused_count)} />
            <StatCard label="Breached" value={String(health.breached_count)} />
            <StatCard
              label="Rotation Due / Stale"
              value={`${health.rotation_due_count} / ${health.old_unchanged_count}`}
            />
          </div>

          <section className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            <div className="rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-surface)] p-5 shadow-sm">
              <h2 className="text-base font-semibold text-[var(--color-ink)]">
                Security Recommendations
              </h2>
              <p className="mt-1 text-xs text-[var(--color-ink-muted)]">
                Actionable remediation items derived from encrypted metadata and HMAC fingerprints.
              </p>
              <ul className="mt-4 space-y-2 text-sm text-[var(--color-ink)]">
                {health.recommendations.map((rec, idx) => (
                  <li
                    key={idx}
                    className="rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-surface-subtle)] px-3 py-2"
                  >
                    {rec}
                  </li>
                ))}
              </ul>
            </div>

            <div className="rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-surface)] p-5 shadow-sm">
              <h2 className="text-base font-semibold text-[var(--color-ink)]">
                Credential Findings ({health.findings.length})
              </h2>
              {health.findings.length === 0 ? (
                <p className="mt-3 text-sm text-[var(--color-ink-muted)]">
                  No weak, reused, breached, or overdue credentials detected.
                </p>
              ) : (
                <ul className="mt-3 max-h-72 space-y-2 overflow-y-auto pr-1">
                  {health.findings.map((f) => (
                    <li
                      key={f.item_id}
                      className="flex items-center justify-between gap-3 rounded-[var(--radius-md)] border border-[var(--color-border)] px-3 py-2 text-sm"
                    >
                      <div className="min-w-0">
                        <Link
                          to={`/vault/${f.item_id}`}
                          className="font-medium text-[var(--color-accent)] hover:underline"
                        >
                          {f.name}
                        </Link>
                        <div className="mt-1 flex flex-wrap gap-1.5">
                          {f.issues.map((issue) => (
                            <span
                              key={issue}
                              className="rounded-full bg-[var(--color-warning)]/15 px-2 py-0.5 text-xs font-medium text-[var(--color-ink)]"
                            >
                              {issue}
                            </span>
                          ))}
                        </div>
                      </div>
                      <span className="shrink-0 text-xs text-[var(--color-ink-muted)]">
                        {f.strength_score != null ? `Score ${f.strength_score}/4` : f.kind}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </section>
        </>
      )}

      {/* Password Generator & Privacy-Preserving Breach Assessor */}
      <section className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <div className="rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-surface)] p-5 shadow-sm">
          <h2 className="text-base font-semibold text-[var(--color-ink)]">
            Secure Password Generator
          </h2>
          <p className="mt-1 text-xs text-[var(--color-ink-muted)]">
            CSPRNG-generated passwords evaluated against strength rules.
          </p>
          <div className="mt-4 grid grid-cols-2 gap-3 text-sm">
            <label className="col-span-2 flex items-center justify-between gap-3">
              <span>Length: {genLength}</span>
              <input
                type="range"
                min={8}
                max={64}
                value={genLength}
                onChange={(e) => setGenLength(Number(e.target.value))}
                className="w-48"
              />
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={genUpper}
                onChange={(e) => setGenUpper(e.target.checked)}
              />
              Uppercase (A-Z)
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={genLower}
                onChange={(e) => setGenLower(e.target.checked)}
              />
              Lowercase (a-z)
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={genDigits}
                onChange={(e) => setGenDigits(e.target.checked)}
              />
              Digits (0-9)
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={genSymbols}
                onChange={(e) => setGenSymbols(e.target.checked)}
              />
              Symbols (!@#$...)
            </label>
            <label className="col-span-2 flex items-center gap-2">
              <input
                type="checkbox"
                checked={excludeAmbiguous}
                onChange={(e) => setExcludeAmbiguous(e.target.checked)}
              />
              Exclude ambiguous characters (0, O, I, l, 1)
            </label>
          </div>
          <div className="mt-4 flex flex-wrap items-center gap-2">
            <Button onClick={() => genMut.mutate()} disabled={genMut.isPending}>
              {genMut.isPending ? 'Generating…' : 'Generate Password'}
            </Button>
            {genMut.data && (
              <Button variant="secondary" onClick={handleCopyGenerated}>
                {copied ? 'Copied' : 'Copy'}
              </Button>
            )}
          </div>
          {genMut.data && (
            <div className="mt-3 rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-surface-subtle)] p-3">
              <code className="block break-all font-mono text-sm text-[var(--color-ink)]">
                {genMut.data.password}
              </code>
              <div className="mt-1 text-xs text-[var(--color-ink-muted)]">
                Strength: {genMut.data.label} ({genMut.data.score}/4)
              </div>
            </div>
          )}
        </div>

        <div className="rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-surface)] p-5 shadow-sm">
          <h2 className="text-base font-semibold text-[var(--color-ink)]">
            Strength &amp; Breach Check (k-Anonymity)
          </h2>
          <p className="mt-1 text-xs text-[var(--color-ink-muted)]">
            Checks strength and SHA-1 prefix against the internal breach dataset without logging or
            transmitting plaintext.
          </p>
          <div className="mt-4 flex gap-2">
            <input
              type="password"
              value={checkSecret}
              onChange={(e) => setCheckSecret(e.target.value)}
              placeholder="Enter candidate password to check…"
              className="flex-1 rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-2 text-sm"
            />
            <Button
              onClick={() => assessMut.mutate(checkSecret)}
              disabled={!checkSecret || assessMut.isPending}
            >
              {assessMut.isPending ? 'Checking…' : 'Assess'}
            </Button>
          </div>
          {assessMut.data && (
            <div className="mt-3 space-y-1.5 rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-surface-subtle)] p-3 text-sm">
              <div>
                Strength: <strong>{assessMut.data.label}</strong> ({assessMut.data.score}/4)
              </div>
              <div>
                Breach status:{' '}
                <strong className={assessMut.data.breached ? 'text-[var(--color-danger)]' : ''}>
                  {assessMut.data.breached
                    ? `Found in breach corpus (${assessMut.data.source})`
                    : `Not found (${assessMut.data.source})`}
                </strong>
              </div>
              {assessMut.data.recommendations.length > 0 && (
                <ul className="list-disc pl-5 text-xs text-[var(--color-ink-muted)]">
                  {assessMut.data.recommendations.map((r, i) => (
                    <li key={i}>{r}</li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>
      </section>

      {/* Password Policies */}
      <section className="rounded-[var(--radius-lg)] border border-[var(--color-border)] bg-[var(--color-surface)] p-5 shadow-sm">
        <h2 className="text-base font-semibold text-[var(--color-ink)]">
          Custom Password Policies
        </h2>
        <p className="mt-1 text-xs text-[var(--color-ink-muted)]">
          Enforced automatically when creating or rotating Vault credentials.
        </p>

        <div className="mt-4 grid grid-cols-1 gap-6 lg:grid-cols-2">
          <div>
            {policies.length === 0 ? (
              <p className="text-sm text-[var(--color-ink-muted)]">
                No custom policies configured yet. Baseline strong-password rules apply.
              </p>
            ) : (
              <ul className="space-y-2">
                {policies.map((p) => (
                  <li
                    key={p.id}
                    className="rounded-[var(--radius-md)] border border-[var(--color-border)] px-3 py-2.5 text-sm"
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-medium text-[var(--color-ink)]">{p.name}</span>
                      {p.is_default && (
                        <span className="rounded-full bg-[var(--color-accent)]/15 px-2 py-0.5 text-xs font-medium text-[var(--color-accent)]">
                          Default
                        </span>
                      )}
                    </div>
                    <div className="mt-1 text-xs text-[var(--color-ink-muted)]">
                      Min length {p.min_length} ·{' '}
                      {[
                        p.require_upper && 'Upper',
                        p.require_lower && 'Lower',
                        p.require_digit && 'Digit',
                        p.require_symbol && 'Symbol',
                      ]
                        .filter(Boolean)
                        .join(', ') || 'No charset restrictions'}
                      {p.max_age_days ? ` · Max age ${p.max_age_days}d` : ''}
                      {p.disallow_reuse ? ' · No reuse' : ''}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>

          {canCreatePolicy && (
            <form onSubmit={handlePolicySubmit} className="space-y-3 text-sm">
              <div>
                <label className="block text-xs font-medium text-[var(--color-ink-muted)]">
                  Policy Name
                </label>
                <input
                  type="text"
                  required
                  value={policyName}
                  onChange={(e) => setPolicyName(e.target.value)}
                  placeholder="e.g. Production Secrets Policy"
                  className="mt-1 w-full rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-2"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <label>
                  <span className="block text-xs font-medium text-[var(--color-ink-muted)]">
                    Min Length
                  </span>
                  <input
                    type="number"
                    min={8}
                    max={128}
                    value={minLength}
                    onChange={(e) => setMinLength(Number(e.target.value))}
                    className="mt-1 w-full rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-2"
                  />
                </label>
                <label>
                  <span className="block text-xs font-medium text-[var(--color-ink-muted)]">
                    Max Age (days)
                  </span>
                  <input
                    type="number"
                    min={1}
                    max={3650}
                    value={maxAgeDays}
                    onChange={(e) => setMaxAgeDays(e.target.value)}
                    className="mt-1 w-full rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-2"
                  />
                </label>
              </div>
              <div className="grid grid-cols-2 gap-2 text-xs">
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={requireUpper}
                    onChange={(e) => setRequireUpper(e.target.checked)}
                  />
                  Require uppercase
                </label>
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={requireLower}
                    onChange={(e) => setRequireLower(e.target.checked)}
                  />
                  Require lowercase
                </label>
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={requireDigit}
                    onChange={(e) => setRequireDigit(e.target.checked)}
                  />
                  Require digit
                </label>
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={requireSymbol}
                    onChange={(e) => setRequireSymbol(e.target.checked)}
                  />
                  Require symbol
                </label>
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={disallowReuse}
                    onChange={(e) => setDisallowReuse(e.target.checked)}
                  />
                  Disallow reuse
                </label>
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={isDefault}
                    onChange={(e) => setIsDefault(e.target.checked)}
                  />
                  Set as tenant default
                </label>
              </div>
              {policyMut.isError && (
                <div className="text-xs text-[var(--color-danger)]">{errText(policyMut.error)}</div>
              )}
              <Button type="submit" disabled={policyMut.isPending || !policyName.trim()}>
                {policyMut.isPending ? 'Saving…' : 'Create Policy'}
              </Button>
            </form>
          )}
        </div>
      </section>
    </div>
  )
}
