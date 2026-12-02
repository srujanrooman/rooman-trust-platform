import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react'
import {
  apiFetch,
  postJson,
  refreshSession,
  setAccessToken,
  setSessionLostHandler,
  type SessionResponse,
} from './api'

export interface Me {
  user: { id: string; email: string; display_name: string; email_verified: boolean }
  tenant: { id: string; name: string; slug: string }
  roles: string[]
  permissions: string[]
  is_platform_admin: boolean
}

type AuthState =
  { status: 'loading' } | { status: 'anonymous' } | { status: 'authenticated'; me: Me }

interface AuthContextValue {
  state: AuthState
  can: (permission: string) => boolean
  login: (email: string, password: string) => Promise<void>
  acceptInvitation: (token: string, displayName: string, password: string) => Promise<void>
  logout: () => Promise<void>
}

const AuthContext = createContext<AuthContextValue | null>(null)

const loadMe = () => apiFetch<Me>('/api/v1/auth/me')

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>({ status: 'loading' })

  useEffect(() => {
    setSessionLostHandler(() => setState({ status: 'anonymous' }))
    let cancelled = false
    void (async () => {
      // Silent restore: the httpOnly refresh cookie (if any) yields a fresh access token.
      const ok = await refreshSession()
      if (cancelled) return
      if (!ok) return setState({ status: 'anonymous' })
      try {
        const me = await loadMe()
        if (!cancelled) setState({ status: 'authenticated', me })
      } catch {
        if (!cancelled) setState({ status: 'anonymous' })
      }
    })()
    return () => {
      cancelled = true
    }
  }, [])

  const establish = useCallback(async (session: SessionResponse) => {
    setAccessToken(session.access_token)
    setState({ status: 'authenticated', me: await loadMe() })
  }, [])

  const login = useCallback(
    async (email: string, password: string) =>
      establish(await postJson<SessionResponse>('/api/v1/auth/login', { email, password })),
    [establish],
  )

  const acceptInvitation = useCallback(
    async (token: string, displayName: string, password: string) =>
      establish(
        await postJson<SessionResponse>('/api/v1/invitations/accept', {
          token,
          display_name: displayName,
          password,
        }),
      ),
    [establish],
  )

  const logout = useCallback(async () => {
    try {
      await postJson('/api/v1/auth/logout')
    } finally {
      setAccessToken(null)
      setState({ status: 'anonymous' })
    }
  }, [])

  const value = useMemo<AuthContextValue>(
    () => ({
      state,
      // UI hint only. The server re-checks every permission on every request.
      can: (permission) =>
        state.status === 'authenticated' && state.me.permissions.includes(permission),
      login,
      acceptInvitation,
      logout,
    }),
    [state, login, acceptInvitation, logout],
  )
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider')
  return ctx
}
