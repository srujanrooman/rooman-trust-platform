/**
 * Background Service Worker coordinator for Rooman Trust Vault Extension.
 */

import { TrustExtensionApiClient } from '../shared/apiClient'
import { createBrowserAdapter, type BrowserAdapter } from '../shared/browserAdapter'
import { matchItemToOrigin, parseStrictOrigin, type VaultItemSummary } from '../shared/origin'
import { ExtensionSessionStore } from '../shared/sessionStore'

export type ExtensionMessage =
  | { type: 'EXT_GET_STATE' }
  | { type: 'EXT_LOGIN'; email: string; password: string; totpCode?: string }
  | { type: 'EXT_STEP_UP'; password?: string; totpCode?: string }
  | { type: 'EXT_LOGOUT' }
  | { type: 'EXT_LIST_ITEMS' }
  | { type: 'EXT_FIND_MATCHES'; origin: string }
  | {
      type: 'EXT_AUTHORIZE_AUTOFILL'
      itemId: string
      origin: string
      justification?: string
    }
  | { type: 'EXT_REVEAL_FOR_COPY'; itemId: string; origin?: string; justification: string }
  | {
      type: 'EXT_GENERATE_PASSWORD'
      length?: number
      includeUpper?: boolean
      includeLower?: boolean
      includeDigits?: boolean
      includeSymbols?: boolean
    }
  | {
      type: 'EXT_CAPTURE_SAVE'
      origin: string
      name: string
      username: string
      password: string
    }
  | { type: 'EXT_CAPTURE_UPDATE'; itemId: string; origin: string; password: string }
  | { type: 'EXT_TOGGLE_FAVORITE'; itemId: string }
  | { type: 'EXT_SAVE_PREFS'; apiBaseUrl?: string; clipboardClearSeconds?: number }
  | { type: 'EXT_GET_HEALTH' }

export class ExtensionCoordinator {
  private store: ExtensionSessionStore
  private api: TrustExtensionApiClient
  private revealTimestamps: number[] = []

  constructor(adapter: BrowserAdapter, api: TrustExtensionApiClient) {
    this.store = new ExtensionSessionStore(adapter)
    this.api = api
  }

  private requireSession() {
    const sess = this.store.getSession()
    if (!sess) {
      throw new Error('Authentication required or session expired')
    }
    return sess
  }

  private enforceRevealRateLimit(): void {
    const now = Date.now()
    this.revealTimestamps = this.revealTimestamps.filter((ts) => now - ts < 60_000)
    if (this.revealTimestamps.length >= 20) {
      throw new Error('Rate limit exceeded for secret reveal operations')
    }
    this.revealTimestamps.push(now)
  }

  async handleMessage(
    msg: ExtensionMessage,
    senderContext?: { tabUrl?: string },
  ): Promise<unknown> {
    await this.store.hydrate()
    const prefs = await this.store.getPreferences()

    switch (msg.type) {
      case 'EXT_GET_STATE': {
        const sess = this.store.getSession()
        return {
          authenticated: Boolean(sess),
          email: sess?.email ?? null,
          tenantId: sess?.tenantId ?? null,
          stepUpValid: this.store.hasValidStepUp(),
          preferences: prefs,
        }
      }

      case 'EXT_LOGIN': {
        const res = await this.api.login(prefs.apiBaseUrl, msg.email, msg.password, msg.totpCode)
        await this.store.setSession({
          accessToken: res.access_token,
          expiresAtMs: Date.now() + res.expires_in * 1000,
          userId: res.user_id,
          tenantId: res.tenant_id,
          email: msg.email,
          stepUpValidUntilMs: 0,
        })
        return { authenticated: true, email: msg.email, tenantId: res.tenant_id }
      }

      case 'EXT_STEP_UP': {
        const sess = this.requireSession()
        const res = await this.api.stepUp(prefs.apiBaseUrl, sess.accessToken, {
          password: msg.password,
          totp_code: msg.totpCode,
        })
        sess.stepUpValidUntilMs = new Date(res.expires_at).getTime()
        await this.store.setSession(sess)
        return { stepUpValid: res.step_up_valid, expiresAt: res.expires_at }
      }

      case 'EXT_LOGOUT': {
        const sess = this.store.getSession()
        if (sess) {
          try {
            await this.api.logout(prefs.apiBaseUrl, sess.accessToken)
          } catch {
            // always clear local volatile session even if remote logout fails
          }
        }
        await this.store.clearSession()
        return { authenticated: false }
      }

      case 'EXT_LIST_ITEMS': {
        const sess = this.requireSession()
        const data = await this.api.listVaultItems(prefs.apiBaseUrl, sess.accessToken, {
          status: 'active',
          limit: 100,
        })
        return data
      }

      case 'EXT_FIND_MATCHES': {
        const sess = this.requireSession()
        const cleanOrigin = parseStrictOrigin(msg.origin)
        if (!cleanOrigin) return { items: [] }
        if (senderContext?.tabUrl) {
          const tabOrigin = parseStrictOrigin(senderContext.tabUrl)
          if (tabOrigin !== cleanOrigin) {
            throw new Error('Origin mismatch between tab and autofill request')
          }
        }
        const data = await this.api.listVaultItems(prefs.apiBaseUrl, sess.accessToken, {
          status: 'active',
          limit: 100,
        })
        const matches = data.items.filter((it: VaultItemSummary) =>
          matchItemToOrigin(it, cleanOrigin),
        )
        return { items: matches }
      }

      case 'EXT_AUTHORIZE_AUTOFILL': {
        const sess = this.requireSession()
        const cleanOrigin = parseStrictOrigin(msg.origin)
        if (!cleanOrigin) {
          throw new Error('Refusing autofill for untrusted origin')
        }
        if (senderContext?.tabUrl && parseStrictOrigin(senderContext.tabUrl) !== cleanOrigin) {
          throw new Error('Origin mismatch between sender tab and target origin')
        }
        this.enforceRevealRateLimit()
        const itemsRes = await this.api.listVaultItems(prefs.apiBaseUrl, sess.accessToken, {
          status: 'active',
          limit: 100,
        })
        const target = itemsRes.items.find((it) => it.id === msg.itemId)
        if (!target || !matchItemToOrigin(target, cleanOrigin)) {
          throw new Error('Selected credential does not match the current website origin')
        }
        const revealed = await this.api.revealVaultItem(
          prefs.apiBaseUrl,
          sess.accessToken,
          msg.itemId,
          msg.justification || `Browser extension autofill for ${cleanOrigin}`,
        )
        await this.store.recordRecentItem(msg.itemId)
        await this.api
          .recordAutofillAudit(
            prefs.apiBaseUrl,
            sess.accessToken,
            msg.itemId,
            cleanOrigin,
            'autofill',
          )
          .catch(() => undefined)
        return {
          itemId: msg.itemId,
          username: target.description || target.name,
          secret: revealed.secret,
        }
      }

      case 'EXT_REVEAL_FOR_COPY': {
        const sess = this.requireSession()
        this.enforceRevealRateLimit()
        const revealed = await this.api.revealVaultItem(
          prefs.apiBaseUrl,
          sess.accessToken,
          msg.itemId,
          msg.justification,
        )
        await this.store.recordRecentItem(msg.itemId)
        await this.api
          .recordAutofillAudit(
            prefs.apiBaseUrl,
            sess.accessToken,
            msg.itemId,
            msg.origin || prefs.apiBaseUrl,
            'clipboard_copy',
          )
          .catch(() => undefined)
        return { secret: revealed.secret }
      }

      case 'EXT_GENERATE_PASSWORD': {
        const sess = this.requireSession()
        return this.api.generatePassword(prefs.apiBaseUrl, sess.accessToken, {
          length: msg.length ?? 20,
          include_upper: msg.includeUpper ?? true,
          include_lower: msg.includeLower ?? true,
          include_digits: msg.includeDigits ?? true,
          include_symbols: msg.includeSymbols ?? true,
          exclude_ambiguous: true,
        })
      }

      case 'EXT_CAPTURE_SAVE': {
        const sess = this.requireSession()
        const cleanOrigin = parseStrictOrigin(msg.origin)
        if (!cleanOrigin) {
          throw new Error('Cannot save credential for untrusted origin')
        }
        const created = await this.api.createVaultItem(prefs.apiBaseUrl, sess.accessToken, {
          kind: 'credential',
          name: msg.name.trim() || new URL(cleanOrigin).hostname,
          secret_value: msg.password,
          description: msg.username,
          tags: [`origin:${cleanOrigin}`, `domain:${new URL(cleanOrigin).hostname}`],
        })
        await this.store.recordRecentItem(created.id)
        return created
      }

      case 'EXT_CAPTURE_UPDATE': {
        const sess = this.requireSession()
        const cleanOrigin = parseStrictOrigin(msg.origin)
        if (!cleanOrigin) {
          throw new Error('Cannot update credential for untrusted origin')
        }
        return this.api.rotateVaultItem(
          prefs.apiBaseUrl,
          sess.accessToken,
          msg.itemId,
          msg.password,
        )
      }

      case 'EXT_TOGGLE_FAVORITE': {
        const favorites = await this.store.toggleFavorite(msg.itemId)
        return { favoriteItemIds: favorites }
      }

      case 'EXT_SAVE_PREFS': {
        return this.store.savePreferences({
          ...(msg.apiBaseUrl ? { apiBaseUrl: msg.apiBaseUrl.trim() } : {}),
          ...(typeof msg.clipboardClearSeconds === 'number'
            ? { clipboardClearSeconds: Math.max(5, Math.min(msg.clipboardClearSeconds, 300)) }
            : {}),
        })
      }

      case 'EXT_GET_HEALTH': {
        const sess = this.requireSession()
        return this.api.getVaultHealth(prefs.apiBaseUrl, sess.accessToken)
      }
    }
  }
}

declare const chrome:
  | {
      runtime?: {
        onMessage?: {
          addListener: (
            cb: (
              msg: ExtensionMessage,
              sender: { tab?: { url?: string } },
              sendResponse: (resp: unknown) => void,
            ) => boolean,
          ) => void
        }
      }
    }
  | undefined

if (typeof chrome !== 'undefined' && chrome?.runtime?.onMessage) {
  const coordinator = new ExtensionCoordinator(
    createBrowserAdapter(),
    new TrustExtensionApiClient(),
  )
  chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
    coordinator
      .handleMessage(msg, { tabUrl: sender.tab?.url })
      .then((data) => sendResponse({ ok: true, data }))
      .catch((err: unknown) =>
        sendResponse({ ok: false, error: err instanceof Error ? err.message : 'Request failed' }),
      )
    return true
  })
}
