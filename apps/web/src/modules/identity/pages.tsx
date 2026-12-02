import { useState, type FormEvent, type ReactNode } from 'react'
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router-dom'
import { ApiError, postJson } from '../../services/api'
import { useAuth } from '../../services/auth'

function Card({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="mx-auto mt-16 max-w-sm rounded border bg-white p-6">
      <h1 className="mb-4 text-xl font-semibold">{title}</h1>
      {children}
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
    <label className="mb-3 block text-sm">
      <span className="mb-1 block font-medium">{props.label}</span>
      <input
        className="w-full rounded border px-3 py-2"
        type={props.type ?? 'text'}
        value={props.value}
        required
        minLength={props.minLength}
        autoComplete={props.autoComplete}
        onChange={(e) => props.onChange(e.target.value)}
      />
    </label>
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
  <button
    type="submit"
    disabled={busy}
    className="w-full rounded bg-brand px-4 py-2 text-white disabled:opacity-60"
  >
    {children}
  </button>
)

const ErrorText = ({ error }: { error: string | null }) =>
  error ? (
    <p role="alert" className="mb-3 text-sm text-red-700">
      {error}
    </p>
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
    <Card title="Sign in to Rooman Trust">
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
      <p className="mt-4 text-sm">
        <Link className="underline" to="/forgot-password">
          Forgot password?
        </Link>{' '}
        ·{' '}
        <Link className="underline" to="/register">
          Create an organization
        </Link>
      </p>
    </Card>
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
      <Card title="Check your details">
        <p className="text-sm">
          If this address can be registered, your organization has been created. You can now{' '}
          <Link className="underline" to="/login">
            sign in
          </Link>
          .
        </p>
      </Card>
    )
  }
  return (
    <Card title="Create your organization">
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
    </Card>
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
  if (!token) return <Card title="Invitation">This invitation link is incomplete.</Card>
  return (
    <Card title="Join your team on Rooman Trust">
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
    </Card>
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
    return <Card title="Check your email">If the account exists, a reset link is on its way.</Card>
  }
  return (
    <Card title="Reset your password">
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
    </Card>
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
      <Card title="Password updated">
        <Link className="underline" to="/login">
          Sign in
        </Link>
      </Card>
    )
  }
  return (
    <Card title="Choose a new password">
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
    </Card>
  )
}
