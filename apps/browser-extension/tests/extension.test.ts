import { describe, expect, it, vi } from 'vitest'
import { ExtensionCoordinator } from '../src/background/serviceWorker'
import {
  applyAuthorizedAutofill,
  attachCapturePromptOnSubmit,
  detectLoginForms,
} from '../src/content/autofillAgent'
import { TrustExtensionApiClient } from '../src/shared/apiClient'
import type { BrowserAdapter, BrowserStorageArea } from '../src/shared/browserAdapter'
import {
  isFormActionSafe,
  matchItemToOrigin,
  parseStrictOrigin,
  type VaultItemSummary,
} from '../src/shared/origin'

function makeMemoryAdapter(): {
  adapter: BrowserAdapter
  storageMap: Map<string, unknown>
  sessionMap: Map<string, unknown>
} {
  const storageMap = new Map<string, unknown>()
  const sessionMap = new Map<string, unknown>()
  const makeArea = (m: Map<string, unknown>): BrowserStorageArea => ({
    async get(keys) {
      const out: Record<string, unknown> = {}
      for (const k of keys) if (m.has(k)) out[k] = m.get(k)
      return out
    },
    async set(items) {
      for (const [k, v] of Object.entries(items)) m.set(k, v)
    },
    async remove(keys) {
      for (const k of keys) m.delete(k)
    },
  })
  return {
    storageMap,
    sessionMap,
    adapter: {
      storageLocal: makeArea(storageMap),
      storageSession: makeArea(sessionMap),
      sendMessage: vi.fn(),
      openTab: vi.fn(),
    },
  }
}

describe('Rooman Trust Extension Origin & Form Security', () => {
  it('validates strict origins and blocks deceptive schemes', () => {
    expect(parseStrictOrigin('https://app.rooman.test/login')).toBe('https://app.rooman.test')
    expect(parseStrictOrigin('http://127.0.0.1:8000/api')).toBe('http://127.0.0.1:8000')
    expect(parseStrictOrigin('http://insecure.example.com/login')).toBeNull()
    expect(parseStrictOrigin('javascript:alert(1)')).toBeNull()
    expect(parseStrictOrigin('data:text/html,hi')).toBeNull()
  })

  it('matches active Vault items by exact origin/domain tag only', () => {
    const item: VaultItemSummary = {
      id: 'v1',
      kind: 'credential',
      name: 'Portal Login',
      description: 'alice@rooman.test',
      tags: ['origin:https://portal.rooman.test'],
      status: 'active',
      rotation_due_on: null,
    }
    expect(matchItemToOrigin(item, 'https://portal.rooman.test/login')).toBe(true)
    expect(matchItemToOrigin(item, 'https://evil-portal.rooman.test/login')).toBe(false)
    expect(matchItemToOrigin({ ...item, status: 'archived' }, 'https://portal.rooman.test')).toBe(false)
  })

  it('blocks cross-origin deceptive form actions and non-top frames', () => {
    expect(isFormActionSafe('/login', 'https://portal.rooman.test')).toBe(true)
    expect(isFormActionSafe('https://portal.rooman.test/auth', 'https://portal.rooman.test')).toBe(true)
    expect(isFormActionSafe('https://attacker.test/steal', 'https://portal.rooman.test')).toBe(false)

    document.body.innerHTML = `
      <form id="good" action="/login">
        <input type="email" name="email" />
        <input type="password" name="password" />
      </form>
      <form id="evil" action="https://attacker.test/steal">
        <input type="email" name="email" />
        <input type="password" name="password" />
      </form>
    `
    const fakeWin = {
      top: undefined as unknown as Window,
      self: undefined as unknown as Window,
      location: { href: 'https://portal.rooman.test/login' },
      getComputedStyle: () => ({ display: 'block', visibility: 'visible', opacity: '1' }),
    } as unknown as Window
    ;(fakeWin as { top: Window; self: Window }).top = fakeWin
    ;(fakeWin as { top: Window; self: Window }).self = fakeWin

    const detected = detectLoginForms(document, fakeWin)
    expect(detected).toHaveLength(1)
    expect(detected[0]!.form.id).toBe('good')

    // Reject iframe context (window.top !== window.self)
    const iframeWin = { ...fakeWin, top: {} as Window } as unknown as Window
    expect(detectLoginForms(document, iframeWin)).toHaveLength(0)

    // Authorized autofill populates fields
    applyAuthorizedAutofill(detected[0]!, 'alice@rooman.test', 'TestSecret!123')
    expect(detected[0]!.usernameInput?.value).toBe('alice@rooman.test')
    expect(detected[0]!.passwordInputs[0]?.value).toBe('TestSecret!123')

    // Capture prompt mounts on submit without saving silently
    const onSave = vi.fn().mockResolvedValue(undefined)
    attachCapturePromptOnSubmit(document, fakeWin, detected[0]!, onSave)
    detected[0]!.form.dispatchEvent(new Event('submit', { cancelable: true }))
    expect(document.querySelector('[data-rooman-vault-capture="true"]')).not.toBeNull()
    expect(onSave).not.toHaveBeenCalled()
  })
})

describe('Rooman Trust Extension Coordinator & Storage Security', () => {
  it('never persists tokens or secrets to storageLocal and enforces origin & expiry', async () => {
    const { adapter, storageMap } = makeMemoryAdapter()
    const fetchMock = vi.fn(async (url: string | URL | Request) => {
      const u = typeof url === 'string' ? url : url.toString()
      if (u.endsWith('/api/v1/auth/login')) {
        return new Response(
          JSON.stringify({
            access_token: 'jwt_ephemeral_token',
            expires_in: 900,
            user_id: 'u1',
            tenant_id: 't1',
          }),
          { status: 200 },
        )
      }
      if (u.includes('/api/v1/vault/items?')) {
        return new Response(
          JSON.stringify({
            items: [
              {
                id: 'item-1',
                kind: 'credential',
                name: 'Portal',
                description: 'alice@rooman.test',
                tags: ['origin:https://portal.rooman.test'],
                status: 'active',
                rotation_due_on: null,
              },
            ],
          }),
          { status: 200 },
        )
      }
      if (u.endsWith('/api/v1/vault/items/item-1/reveal')) {
        return new Response(JSON.stringify({ secret: 'Decrypted!Pass99', key_ref: 'local-v1' }), {
          status: 200,
        })
      }
      if (u.endsWith('/autofill-audit') || u.endsWith('/api/v1/auth/logout')) {
        return new Response(JSON.stringify({ recorded: true }), { status: 200 })
      }
      return new Response('{}', { status: 200 })
    })

    const coord = new ExtensionCoordinator(adapter, new TrustExtensionApiClient(fetchMock as typeof fetch))
    await coord.handleMessage({
      type: 'EXT_LOGIN',
      email: 'alice@rooman.test',
      password: 'LoginPass!123',
    })

    // Ensure token & password are NOT in persistent storageLocal
    const dumped = JSON.stringify(Array.from(storageMap.entries()))
    expect(dumped).not.toContain('jwt_ephemeral_token')
    expect(dumped).not.toContain('LoginPass!123')

    // Rejects sender tab origin mismatch
    await expect(
      coord.handleMessage(
        { type: 'EXT_AUTHORIZE_AUTOFILL', itemId: 'item-1', origin: 'https://portal.rooman.test' },
        { tabUrl: 'https://attacker.test/phish' },
      ),
    ).rejects.toThrow(/Origin mismatch/)

    // Authorized autofill succeeds for matching tab origin
    const fill = (await coord.handleMessage(
      { type: 'EXT_AUTHORIZE_AUTOFILL', itemId: 'item-1', origin: 'https://portal.rooman.test' },
      { tabUrl: 'https://portal.rooman.test/login' },
    )) as { secret: string; username: string }
    expect(fill.secret).toBe('Decrypted!Pass99')
    expect(fill.username).toBe('alice@rooman.test')

    // Rehydrates across MV3 service worker restart via volatile storageSession
    const coordRestarted = new ExtensionCoordinator(
      adapter,
      new TrustExtensionApiClient(fetchMock as typeof fetch),
    )
    const stateAfterRestart = (await coordRestarted.handleMessage({
      type: 'EXT_GET_STATE',
    })) as { authenticated: boolean }
    expect(stateAfterRestart.authenticated).toBe(true)

    // Logout clears session
    await coordRestarted.handleMessage({ type: 'EXT_LOGOUT' })
    await expect(coordRestarted.handleMessage({ type: 'EXT_LIST_ITEMS' })).rejects.toThrow(
      /Authentication required/,
    )
  })
})
