import { useEffect, useState, type FormEvent } from 'react'
import type { ExtensionMessage } from '../background/serviceWorker'
import { createBrowserAdapter } from '../shared/browserAdapter'
import type { VaultItemSummary } from '../shared/origin'
import type { ExtensionPreferences } from '../shared/sessionStore'

type BgResponse<T> = { ok: boolean; data?: T; error?: string }

const adapter = createBrowserAdapter()

async function callBg<T>(msg: ExtensionMessage): Promise<T> {
  const res = await adapter.sendMessage<BgResponse<T>>(msg)
  if (!res?.ok) throw new Error(res?.error || 'Request failed')
  return res.data as T
}

export function PopupApp() {
  const [authenticated, setAuthenticated] = useState(false)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [totpCode, setTotpCode] = useState('')
  const [stepUpValid, setStepUpValid] = useState(false)
  const [prefs, setPrefs] = useState<ExtensionPreferences | null>(null)
  const [items, setItems] = useState<VaultItemSummary[]>([])
  const [healthScore, setHealthScore] = useState<number | null>(null)
  const [search, setSearch] = useState('')
  const [tab, setTab] = useState<'vault' | 'favorites' | 'recent' | 'generator'>('vault')
  const [selectedItem, setSelectedItem] = useState<VaultItemSummary | null>(null)
  const [stepUpPassword, setStepUpPassword] = useState('')
  const [genLength, setGenLength] = useState(20)
  const [generatedPw, setGeneratedPw] = useState('')
  const [statusMsg, setStatusMsg] = useState<string | null>(null)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  async function refreshState() {
    try {
      const st = await callBg<{
        authenticated: boolean
        email: string | null
        stepUpValid: boolean
        preferences: ExtensionPreferences
      }>({ type: 'EXT_GET_STATE' })
      setAuthenticated(st.authenticated)
      setStepUpValid(st.stepUpValid)
      setPrefs(st.preferences)
      if (st.authenticated) {
        const list = await callBg<{ items: VaultItemSummary[] }>({ type: 'EXT_LIST_ITEMS' })
        setItems(list.items ?? [])
        const h = await callBg<{ health_score: number }>({ type: 'EXT_GET_HEALTH' }).catch(
          () => null,
        )
        if (h) setHealthScore(h.health_score)
      }
    } catch (e) {
      setErrorMsg(e instanceof Error ? e.message : 'Failed to load state')
    }
  }

  useEffect(() => {
    void refreshState()
  }, [])

  async function handleLogin(e: FormEvent) {
    e.preventDefault()
    setErrorMsg(null)
    try {
      await callBg({
        type: 'EXT_LOGIN',
        email: email.trim(),
        password,
        totpCode: totpCode.trim() || undefined,
      })
      setPassword('')
      setTotpCode('')
      await refreshState()
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Login failed')
    }
  }

  async function handleLogout() {
    await callBg({ type: 'EXT_LOGOUT' })
    setAuthenticated(false)
    setItems([])
    setSelectedItem(null)
    setStatusMsg('Logged out securely.')
  }

  async function handleCopySecret(item: VaultItemSummary) {
    setErrorMsg(null)
    setStatusMsg(null)
    try {
      const res = await callBg<{ secret: string }>({
        type: 'EXT_REVEAL_FOR_COPY',
        itemId: item.id,
        justification: 'Browser extension clipboard copy',
      })
      await navigator.clipboard?.writeText(res.secret)
      const clearSec = prefs?.clipboardClearSeconds ?? 30
      setStatusMsg(`Copied to clipboard (auto-clears in ${clearSec}s).`)
      setTimeout(() => {
        void navigator.clipboard?.writeText('')
      }, clearSec * 1000)
      await refreshState()
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Reveal failed (step-up may be required)')
    }
  }

  async function handleStepUp(e: FormEvent) {
    e.preventDefault()
    setErrorMsg(null)
    try {
      await callBg({ type: 'EXT_STEP_UP', password: stepUpPassword })
      setStepUpPassword('')
      setStepUpValid(true)
      setStatusMsg('Step-up verification complete.')
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Step-up failed')
    }
  }

  async function handleGenerate() {
    setErrorMsg(null)
    try {
      const res = await callBg<{ password: string; label: string }>({
        type: 'EXT_GENERATE_PASSWORD',
        length: genLength,
      })
      setGeneratedPw(res.password)
      setStatusMsg(`Generated ${res.label} password.`)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Generation failed')
    }
  }

  const favIds = new Set(prefs?.favoriteItemIds ?? [])
  const recentIds = prefs?.recentItemIds ?? []
  const q = search.trim().toLowerCase()
  const filtered = items.filter((it) => {
    if (tab === 'favorites' && !favIds.has(it.id)) return false
    if (tab === 'recent' && !recentIds.includes(it.id)) return false
    if (q) {
      return (
        it.name.toLowerCase().includes(q) ||
        (it.description ?? '').toLowerCase().includes(q) ||
        it.tags.some((t) => t.toLowerCase().includes(q))
      )
    }
    return true
  })

  return (
    <div
      style={{
        width: 360,
        minHeight: 460,
        background: '#efefef',
        color: '#1a1c1e',
        fontFamily: 'system-ui, -apple-system, sans-serif',
        padding: 14,
      }}
    >
      <header
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          background: '#1a1c1e',
          color: '#ffffff',
          padding: '10px 14px',
          borderRadius: 16,
          marginBottom: 12,
        }}
      >
        <div>
          <div style={{ fontWeight: 700, fontSize: 14 }}>Rooman Trust Vault</div>
          {healthScore != null && (
            <div style={{ fontSize: 11, color: '#d4d4d8' }}>Health Score: {healthScore}%</div>
          )}
        </div>
        <div style={{ display: 'flex', gap: 6 }}>
          <button
            type="button"
            onClick={() => void adapter.openTab(`${prefs?.apiBaseUrl ?? 'http://127.0.0.1:5173'}/vault`)}
            style={{
              background: '#2d7a3e',
              color: '#fff',
              border: 'none',
              borderRadius: 999,
              padding: '4px 10px',
              fontSize: 11,
              cursor: 'pointer',
            }}
          >
            Open Vault
          </button>
          {authenticated && (
            <button
              type="button"
              onClick={() => void handleLogout()}
              style={{
                background: 'transparent',
                color: '#d4d4d8',
                border: '1px solid #52525b',
                borderRadius: 999,
                padding: '4px 10px',
                fontSize: 11,
                cursor: 'pointer',
              }}
            >
              Logout
            </button>
          )}
        </div>
      </header>

      {errorMsg && (
        <div
          role="alert"
          style={{
            background: 'rgba(232, 83, 56, 0.18)',
            border: '1px solid #e85338',
            borderRadius: 12,
            padding: 8,
            fontSize: 12,
            marginBottom: 10,
          }}
        >
          {errorMsg}
        </div>
      )}
      {statusMsg && (
        <div
          role="status"
          style={{
            background: 'rgba(78, 191, 91, 0.2)',
            border: '1px solid #2d7a3e',
            borderRadius: 12,
            padding: 8,
            fontSize: 12,
            marginBottom: 10,
          }}
        >
          {statusMsg}
        </div>
      )}

      {!authenticated ? (
        <form
          onSubmit={handleLogin}
          style={{
            background: '#ffffff',
            borderRadius: 16,
            padding: 14,
            display: 'flex',
            flexDirection: 'column',
            gap: 10,
          }}
        >
          <div style={{ fontWeight: 600, fontSize: 13 }}>Sign in to Rooman Trust</div>
          <input
            required
            type="email"
            placeholder="Email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            style={{ padding: 8, borderRadius: 10, border: '1px solid #d4d4d8' }}
          />
          <input
            required
            type="password"
            placeholder="Password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            style={{ padding: 8, borderRadius: 10, border: '1px solid #d4d4d8' }}
          />
          <input
            placeholder="TOTP Code (if MFA enabled)"
            value={totpCode}
            onChange={(e) => setTotpCode(e.target.value)}
            style={{ padding: 8, borderRadius: 10, border: '1px solid #d4d4d8' }}
          />
          <button
            type="submit"
            style={{
              background: '#1a1c1e',
              color: '#ffffff',
              border: 'none',
              borderRadius: 999,
              padding: 9,
              fontWeight: 600,
              cursor: 'pointer',
            }}
          >
            Sign In
          </button>
        </form>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          <div style={{ display: 'flex', gap: 6 }}>
            {(['vault', 'favorites', 'recent', 'generator'] as const).map((t) => (
              <button
                key={t}
                type="button"
                onClick={() => setTab(t)}
                style={{
                  flex: 1,
                  padding: '6px 4px',
                  borderRadius: 999,
                  border: 'none',
                  background: tab === t ? '#1a1c1e' : '#ffffff',
                  color: tab === t ? '#ffffff' : '#1a1c1e',
                  fontSize: 11,
                  fontWeight: 600,
                  cursor: 'pointer',
                }}
              >
                {t.charAt(0).toUpperCase() + t.slice(1)}
              </button>
            ))}
          </div>

          {!stepUpValid && (
            <form
              onSubmit={handleStepUp}
              style={{
                background: 'rgba(249, 212, 96, 0.35)',
                borderRadius: 12,
                padding: 8,
                display: 'flex',
                gap: 6,
              }}
            >
              <input
                type="password"
                placeholder="Step-up password to reveal"
                value={stepUpPassword}
                onChange={(e) => setStepUpPassword(e.target.value)}
                style={{ flex: 1, padding: 6, borderRadius: 8, border: '1px solid #a1a1aa', fontSize: 11 }}
              />
              <button
                type="submit"
                style={{
                  background: '#1a1c1e',
                  color: '#fff',
                  border: 'none',
                  borderRadius: 999,
                  padding: '4px 10px',
                  fontSize: 11,
                  cursor: 'pointer',
                }}
              >
                Verify
              </button>
            </form>
          )}

          {tab === 'generator' ? (
            <div style={{ background: '#ffffff', borderRadius: 16, padding: 12 }}>
              <div style={{ fontWeight: 600, fontSize: 13, marginBottom: 8 }}>
                Policy-Enforced Generator
              </div>
              <label style={{ display: 'block', fontSize: 12, marginBottom: 8 }}>
                Length: {genLength}
                <input
                  type="range"
                  min={10}
                  max={64}
                  value={genLength}
                  onChange={(e) => setGenLength(Number(e.target.value))}
                  style={{ width: '100%' }}
                />
              </label>
              <button
                type="button"
                onClick={() => void handleGenerate()}
                style={{
                  background: '#2d7a3e',
                  color: '#fff',
                  border: 'none',
                  borderRadius: 999,
                  padding: '7px 14px',
                  fontSize: 12,
                  cursor: 'pointer',
                }}
              >
                Generate Password
              </button>
              {generatedPw && (
                <div style={{ marginTop: 8, padding: 8, background: '#efefef', borderRadius: 8 }}>
                  <code style={{ fontSize: 12, wordBreak: 'break-all' }}>{generatedPw}</code>
                </div>
              )}
            </div>
          ) : (
            <>
              <input
                type="search"
                placeholder="Search credentials…"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                style={{ padding: 8, borderRadius: 12, border: '1px solid #d4d4d8', fontSize: 12 }}
              />
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8, maxHeight: 280, overflowY: 'auto' }}>
                {filtered.map((item) => (
                  <div
                    key={item.id}
                    style={{
                      background: '#ffffff',
                      borderRadius: 12,
                      padding: 10,
                      border: '1px solid #d4d4d8',
                    }}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <button
                        type="button"
                        onClick={() => setSelectedItem(item)}
                        style={{
                          background: 'none',
                          border: 'none',
                          padding: 0,
                          fontWeight: 600,
                          fontSize: 13,
                          cursor: 'pointer',
                          textAlign: 'left',
                        }}
                      >
                        {item.name}
                      </button>
                      <button
                        type="button"
                        onClick={() => void callBg({ type: 'EXT_TOGGLE_FAVORITE', itemId: item.id }).then(refreshState)}
                        style={{ background: 'none', border: 'none', cursor: 'pointer', fontSize: 13 }}
                        aria-label="Toggle favorite"
                      >
                        {favIds.has(item.id) ? '★' : '☆'}
                      </button>
                    </div>
                    <div style={{ fontSize: 11, color: '#4b5563', marginTop: 2 }}>
                      {item.description || item.kind}
                      {item.is_weak && ' · Weak'}
                      {item.is_breached && ' · Breached'}
                      {item.rotation_due_on && ` · Due ${item.rotation_due_on}`}
                    </div>
                    <div style={{ display: 'flex', gap: 6, marginTop: 6 }}>
                      <button
                        type="button"
                        onClick={() => void handleCopySecret(item)}
                        style={{
                          background: '#1a1c1e',
                          color: '#fff',
                          border: 'none',
                          borderRadius: 999,
                          padding: '4px 10px',
                          fontSize: 11,
                          cursor: 'pointer',
                        }}
                      >
                        Copy Secret
                      </button>
                    </div>
                  </div>
                ))}
                {filtered.length === 0 && (
                  <div style={{ fontSize: 12, color: '#4b5563', textAlign: 'center', padding: 16 }}>
                    No matching Vault items.
                  </div>
                )}
              </div>
              {selectedItem && (
                <div style={{ background: '#ffffff', borderRadius: 12, padding: 10, fontSize: 11 }}>
                  <strong>{selectedItem.name}</strong> ({selectedItem.kind}) · Tags:{' '}
                  {selectedItem.tags.join(', ') || 'none'}
                </div>
              )}
            </>
          )}
        </div>
      )}
    </div>
  )
}
