import { useEffect, useState, type FormEvent } from 'react'
import type { ExtensionMessage } from '../background/serviceWorker'
import { createBrowserAdapter } from '../shared/browserAdapter'
import { parseStrictOrigin } from '../shared/origin'
import type { ExtensionPreferences } from '../shared/sessionStore'

const adapter = createBrowserAdapter()

export function OptionsApp() {
  const [apiBaseUrl, setApiBaseUrl] = useState('http://127.0.0.1:8000')
  const [clipboardClearSeconds, setClipboardClearSeconds] = useState(30)
  const [savedMsg, setSavedMsg] = useState<string | null>(null)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  useEffect(() => {
    void adapter
      .sendMessage<{ ok: boolean; data?: { preferences: ExtensionPreferences } }>({
        type: 'EXT_GET_STATE',
      } satisfies ExtensionMessage)
      .then((res) => {
        if (res?.ok && res.data?.preferences) {
          setApiBaseUrl(res.data.preferences.apiBaseUrl)
          setClipboardClearSeconds(res.data.preferences.clipboardClearSeconds)
        }
      })
      .catch(() => undefined)
  }, [])

  async function handleSave(e: FormEvent) {
    e.preventDefault()
    setSavedMsg(null)
    setErrorMsg(null)
    const clean = parseStrictOrigin(apiBaseUrl)
    if (!clean) {
      setErrorMsg('API Base URL must use HTTPS (or http://localhost / http://127.0.0.1 for local dev).')
      return
    }
    const res = await adapter.sendMessage<{ ok: boolean; error?: string }>({
      type: 'EXT_SAVE_PREFS',
      apiBaseUrl: clean,
      clipboardClearSeconds,
    } satisfies ExtensionMessage)
    if (res?.ok) {
      setSavedMsg('Extension settings saved.')
    } else {
      setErrorMsg(res?.error || 'Failed to save settings')
    }
  }

  return (
    <main
      style={{
        maxWidth: 520,
        margin: '32px auto',
        padding: 24,
        background: '#ffffff',
        borderRadius: 16,
        fontFamily: 'system-ui, sans-serif',
        color: '#1a1c1e',
      }}
    >
      <h1 style={{ fontSize: 18, fontWeight: 700 }}>Rooman Trust Vault Extension Options</h1>
      <p style={{ fontSize: 13, color: '#4b5563' }}>
        Access tokens and secrets are kept strictly in volatile background memory and are never persisted to disk.
      </p>
      <form onSubmit={handleSave} style={{ display: 'flex', flexDirection: 'column', gap: 12, marginTop: 16 }}>
        <label style={{ fontSize: 13 }}>
          <div style={{ fontWeight: 600 }}>Rooman Trust API Origin</div>
          <input
            required
            value={apiBaseUrl}
            onChange={(e) => setApiBaseUrl(e.target.value)}
            style={{ width: '100%', padding: 8, borderRadius: 10, border: '1px solid #d4d4d8', marginTop: 4 }}
          />
        </label>
        <label style={{ fontSize: 13 }}>
          <div style={{ fontWeight: 600 }}>Clipboard Auto-Clear (seconds)</div>
          <input
            type="number"
            min={5}
            max={300}
            value={clipboardClearSeconds}
            onChange={(e) => setClipboardClearSeconds(Number(e.target.value))}
            style={{ width: '100%', padding: 8, borderRadius: 10, border: '1px solid #d4d4d8', marginTop: 4 }}
          />
        </label>
        {errorMsg && <div style={{ color: '#e85338', fontSize: 12 }}>{errorMsg}</div>}
        {savedMsg && <div style={{ color: '#2d7a3e', fontSize: 12 }}>{savedMsg}</div>}
        <button
          type="submit"
          style={{
            background: '#1a1c1e',
            color: '#fff',
            border: 'none',
            borderRadius: 999,
            padding: '10px 16px',
            fontWeight: 600,
            cursor: 'pointer',
          }}
        >
          Save Settings
        </button>
      </form>
    </main>
  )
}
