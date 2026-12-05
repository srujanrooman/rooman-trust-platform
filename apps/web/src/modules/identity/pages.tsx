import { useState, type FormEvent, type ReactNode } from 'react'
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router-dom'
import { ApiError, postJson } from '../../services/api'
import { useAuth } from '../../services/auth'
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
    <div className="flex min-h-screen items-center justify-center bg-[var(--color-surface)] px-4 py-12">
      <ThemeCard className="w-full max-w-md p-7">
        <div className="mb-5">
          <BrandLogo variant="light" />
        </div>
        <h1 className="text-2xl font-semibold text-[var(--color-ink)]">{title}</h1>
        {subtitle ? (
          <p className="mt-1 mb-5 text-sm text-[var(--color-ink-muted)]">{subtitle}</p>
        ) : (
          <div className="mb-5" />
        )}
        {children}
      </ThemeCard>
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
  const { error, busy, submit } = useSubmit(async () => {
    await login(email, password)
    void navigate('/')
  })
  if (state.status === 'authenticated') return <Navigate to="/" replace />
  return (
    <AuthCard
      title="Sign in to Rooman Trust"
      subtitle="Enterprise vendor governance, compliance, and AI review."
    >
      <form onSubmit={(e) => void submit(e)}>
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
        <ErrorText error={error} />
        <Submit busy={busy}>Sign in</Submit>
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
  const [done, setDone] = useState(false)
  const set = (k: keyof typeof form) => (v: string) => setForm((f) => ({ ...f, [k]: v }))
  const { error, busy, submit } = useSubmit(async () => {
    await postJson('/api/v1/auth/register', form)
    setDone(true)
  })
  if (done) {
    return (
      <AuthCard title="Check your details">
        <Alert tone="success" className="mb-4">
          If this address can be registered, your organization has been created.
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
