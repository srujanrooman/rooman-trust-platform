import { useState, type FormEvent, type ReactNode } from 'react'
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router-dom'
import { ApiError, postJson } from '../../services/api'
import { useAuth } from '../../services/auth'
import { LazyGovernanceScene } from '../../shared/motion'
import { Alert, BrandLogo, Button, Card as ThemeCard, Input } from '../../shared/theme'

function AuthCard({
  title,
  subtitle,
  children,
}: {
  title: string
  subtitle?: string
  children: ReactNode
}) {
  return (
    <div className="grid min-h-screen bg-[var(--color-surface)] lg:grid-cols-12">
      <aside className="relative hidden flex-col justify-between overflow-hidden bg-[#1A1C1E] p-10 text-white lg:col-span-5 lg:flex">
        <div
          className="pointer-events-none absolute -top-24 -right-24 h-80 w-80 rounded-full bg-[#508CCC]/25 blur-3xl"
          aria-hidden="true"
        />
        <div
          className="pointer-events-none absolute -bottom-24 -left-24 h-72 w-72 rounded-full bg-[#6D73C2]/25 blur-3xl"
          aria-hidden="true"
        />
        <div className="relative z-10">
          <BrandLogo variant="dark" />
          <p className="mt-8 text-xs font-semibold tracking-wide text-[#F9D460]">
            Rooman Technologies · Staff. Train. Build. Transform.
          </p>
          <h2 className="mt-3 text-3xl font-bold leading-tight tracking-tight text-white">
            AI-First Enterprise Trust, Risk &amp; Governance
          </h2>
          <p className="mt-3 max-w-md text-sm leading-relaxed text-white/80">
            Unify vendor onboarding, contract lifecycles, DPDP privacy compliance,
            envelope-encrypted secrets, and human-reviewed Trust AI in one tenant-isolated
            workspace.
          </p>
        </div>

        <div className="relative z-10 space-y-3">
          <LazyGovernanceScene
            variant="auth"
            className="h-36 w-full rounded-[var(--radius-card)] border border-white/10 bg-white/5"
          />
          <div className="rounded-[var(--radius-card)] border border-white/15 bg-white/5 p-4">
            <p className="text-xs font-semibold text-[#4EBF5B]">Zero-Trust Isolation</p>
            <p className="mt-1 text-xs text-white/80">
              PostgreSQL Row-Level Security and in-memory session tokens enforce strict tenant
              boundaries.
            </p>
          </div>
          <div className="rounded-[var(--radius-card)] border border-white/15 bg-white/5 p-4">
            <p className="text-xs font-semibold text-[#508CCC]">Human-Reviewed Trust AI</p>
            <p className="mt-1 text-xs text-white/80">
              Advisory AI summaries and clause checks with grounded citations and four-eyes
              approval.
            </p>
          </div>
        </div>

        <p className="relative z-10 text-xs text-white/60">
          ISO 27001 · DPDP Ready · Multi-Tenant Enterprise Platform
        </p>
      </aside>

      <div className="flex items-center justify-center px-4 py-12 lg:col-span-7">
        <ThemeCard className="w-full max-w-md p-8 shadow-[var(--shadow-card-hover)]">
          <div className="mb-6">
            <BrandLogo variant="light" />
          </div>
          <h1 className="text-2xl font-bold tracking-tight text-[var(--color-ink)]">{title}</h1>
          {subtitle ? (
            <p className="mt-1.5 mb-6 text-sm text-[var(--color-ink-muted)]">{subtitle}</p>
          ) : (
            <div className="mb-6" />
          )}
          {children}
        </ThemeCard>
      </div>
    </div>
  )
}

function Field(props: {
  label: string
  type?: string
  value: string
  onChange: (v: string) => void
  autoComplete?: string
  minLength?: number
}) {
  return (
    <div className="mb-4">
      <Input
        label={props.label}
        type={props.type ?? 'text'}
        value={props.value}
        required
        minLength={props.minLength}
        autoComplete={props.autoComplete}
        onChange={(e) => props.onChange(e.target.value)}
      />
    </div>
  )
}

function useSubmit(action: () => Promise<void>) {
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setError(null)
    setBusy(true)
    try {
      await action()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Something went wrong. Try again.')
    } finally {
      setBusy(false)
    }
  }
  return { error, busy, submit }
}

const Submit = ({ busy, children }: { busy: boolean; children: ReactNode }) => (
  <Button type="submit" disabled={busy} className="w-full">
    {children}
  </Button>
)

const ErrorText = ({ error }: { error: string | null }) =>
  error ? (
    <Alert tone="danger" className="mb-4">
      {error}
    </Alert>
  ) : null

export function LoginPage() {
  const { state, login } = useAuth()
  const navigate = useNavigate()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [mfaStep, setMfaStep] = useState(false)
  const [totpCode, setTotpCode] = useState('')
  const [recoveryCode, setRecoveryCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  if (state.status === 'authenticated') return <Navigate to="/" replace />
  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    setError(null)
    setBusy(true)
    try {
      await login(email, password, {
        totp_code: totpCode.trim() || undefined,
        recovery_code: recoveryCode.trim() || undefined,
      })
      void navigate('/')
    } catch (err) {
      if (err instanceof ApiError && err.code === 'MFA_REQUIRED') {
        setMfaStep(true)
        setError('Multi-factor authentication required. Enter your authenticator or recovery code.')
      } else {
        setError(err instanceof ApiError ? err.message : 'Something went wrong. Try again.')
      }
    } finally {
      setBusy(false)
    }
  }
  return (
    <AuthCard
      title="Sign in to Rooman Trust"
      subtitle="Enterprise vendor governance, compliance, and AI review."
    >
      <form onSubmit={(e) => void handleSubmit(e)}>
        <Field
          label="Email"
          type="email"
          value={email}
          onChange={setEmail}
          autoComplete="username"
        />
        <Field
          label="Password"
          type="password"
          value={password}
          onChange={setPassword}
          autoComplete="current-password"
        />
        {mfaStep ? (
          <div className="mb-4 space-y-3 rounded-[var(--radius-card)] border border-[var(--color-border)] bg-[var(--color-surface)] p-3">
            <Input
              label="Authenticator Code (6 digits)"
              value={totpCode}
              onChange={(e) => setTotpCode(e.target.value)}
              placeholder="123456"
              autoComplete="one-time-code"
            />
            <Input
              label="Or Recovery Code"
              value={recoveryCode}
              onChange={(e) => setRecoveryCode(e.target.value)}
              placeholder="Backup recovery code"
            />
          </div>
        ) : null}
        <ErrorText error={error} />
        <Submit busy={busy}>{mfaStep ? 'Verify & Sign in' : 'Sign in'}</Submit>
      </form>
      <p className="mt-5 text-sm text-[var(--color-ink-muted)]">
        <Link className="text-[var(--color-link)] underline" to="/forgot-password">
          Forgot password?
        </Link>{' '}
        ·{' '}
        <Link className="text-[var(--color-link)] underline" to="/register">
          Create an organization
        </Link>
      </p>
    </AuthCard>
  )
}

export function RegisterPage() {
  const [form, setForm] = useState({
    organization_name: '',
    display_name: '',
    email: '',
    password: '',
  })
  const [step, setStep] = useState<'form' | 'otp' | 'done'>('form')
  const [otp, setOtp] = useState('')
  const [resendMsg, setResendMsg] = useState<string | null>(null)
  const set = (k: keyof typeof form) => (v: string) => setForm((f) => ({ ...f, [k]: v }))
  const { error, busy, submit } = useSubmit(async () => {
    await postJson('/api/v1/auth/register', form)
    setStep('otp')
  })
  const otpSubmit = useSubmit(async () => {
    await postJson('/api/v1/auth/verify-email-otp', { email: form.email, otp: otp.trim() })
    setStep('done')
  })
  const handleResend = async () => {
    setResendMsg(null)
    await postJson('/api/v1/auth/resend-verification-otp', { email: form.email })
    setResendMsg('A new 6-digit OTP has been sent to your email.')
  }
  if (step === 'done') {
    return (
      <AuthCard title="Email verified">
        <Alert tone="success" className="mb-4">
          Your email is verified and your organization is ready.
        </Alert>
        <p className="text-sm text-[var(--color-ink-muted)]">
          You can now{' '}
          <Link className="text-[var(--color-link)] underline" to="/login">
            sign in
          </Link>
          .
        </p>
      </AuthCard>
    )
  }
  if (step === 'otp') {
    return (
      <AuthCard
        title="Verify your email"
        subtitle={`Enter the 6-digit OTP sent to ${form.email || 'your email'}.`}
      >
        {resendMsg && (
          <Alert tone="info" className="mb-4">
            {resendMsg}
          </Alert>
        )}
        <form onSubmit={(e) => void otpSubmit.submit(e)}>
          <Field label="6-digit OTP" value={otp} onChange={setOtp} autoComplete="one-time-code" />
          <ErrorText error={otpSubmit.error} />
          <Submit busy={otpSubmit.busy}>Verify &amp; Complete</Submit>
        </form>
        <div className="mt-4 flex items-center justify-between text-sm text-[var(--color-ink-muted)]">
          <button
            type="button"
            className="text-[var(--color-link)] underline"
            onClick={() => void handleResend()}
          >
            Resend OTP
          </button>
          <Link className="text-[var(--color-link)] underline" to="/login">
            Back to sign in
          </Link>
        </div>
      </AuthCard>
    )
  }
  return (
    <AuthCard
      title="Create your organization"
      subtitle="Set up your Rooman Trust workspace and administrator account."
    >
      <form onSubmit={(e) => void submit(e)}>
        <Field
          label="Organization name"
          value={form.organization_name}
          onChange={set('organization_name')}
        />
        <Field
          label="Your name"
          value={form.display_name}
          onChange={set('display_name')}
          autoComplete="name"
        />
        <Field
          label="Work email"
          type="email"
          value={form.email}
          onChange={set('email')}
          autoComplete="username"
        />
        <Field
          label="Password (12+ characters)"
          type="password"
          value={form.password}
          onChange={set('password')}
          autoComplete="new-password"
          minLength={12}
        />
        <ErrorText error={error} />
        <Submit busy={busy}>Create organization</Submit>
      </form>
    </AuthCard>
  )
}

export function AcceptInvitationPage() {
  const [params] = useSearchParams()
  const token = params.get('token') ?? ''
  const { acceptInvitation } = useAuth()
  const navigate = useNavigate()
  const [name, setName] = useState('')
  const [password, setPassword] = useState('')
  const { error, busy, submit } = useSubmit(async () => {
    await acceptInvitation(token, name, password)
    void navigate('/')
  })
  if (!token) {
    return (
      <AuthCard title="Invitation">
        <Alert tone="warning">This invitation link is incomplete.</Alert>
      </AuthCard>
    )
  }
  return (
    <AuthCard title="Join your team on Rooman Trust">
      <form onSubmit={(e) => void submit(e)}>
        <Field label="Your name" value={name} onChange={setName} autoComplete="name" />
        <Field
          label="Password (new or existing account)"
          type="password"
          value={password}
          onChange={setPassword}
          autoComplete="new-password"
        />
        <ErrorText error={error} />
        <Submit busy={busy}>Accept invitation</Submit>
      </form>
    </AuthCard>
  )
}

export function ForgotPasswordPage() {
  const [email, setEmail] = useState('')
  const [sent, setSent] = useState(false)
  const { error, busy, submit } = useSubmit(async () => {
    await postJson('/api/v1/auth/password-reset/request', { email })
    setSent(true)
  })
  if (sent) {
    return (
      <AuthCard title="Check your email">
        <Alert tone="info">If the account exists, a reset link is on its way.</Alert>
      </AuthCard>
    )
  }
  return (
    <AuthCard
      title="Reset your password"
      subtitle="Enter your account email to receive a reset link."
    >
      <form onSubmit={(e) => void submit(e)}>
        <Field
          label="Email"
          type="email"
          value={email}
          onChange={setEmail}
          autoComplete="username"
        />
        <ErrorText error={error} />
        <Submit busy={busy}>Send reset link</Submit>
      </form>
    </AuthCard>
  )
}

export function ResetPasswordPage() {
  const [params] = useSearchParams()
  const token = params.get('token') ?? ''
  const [password, setPassword] = useState('')
  const [done, setDone] = useState(false)
  const { error, busy, submit } = useSubmit(async () => {
    await postJson('/api/v1/auth/password-reset/confirm', { token, new_password: password })
    setDone(true)
  })
  if (done) {
    return (
      <AuthCard title="Password updated">
        <Alert tone="success" className="mb-4">
          Your password has been updated.
        </Alert>
        <Link className="text-sm text-[var(--color-link)] underline" to="/login">
          Sign in
        </Link>
      </AuthCard>
    )
  }
  return (
    <AuthCard title="Choose a new password">
      <form onSubmit={(e) => void submit(e)}>
        <Field
          label="New password (12+ characters)"
          type="password"
          value={password}
          onChange={setPassword}
          autoComplete="new-password"
          minLength={12}
        />
        <ErrorText error={error} />
        <Submit busy={busy}>Update password</Submit>
      </form>
    </AuthCard>
  )
}
