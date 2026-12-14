/**
 * Extension session & non-secret preferences store.
 *
 * SECURITY INVARIANT: Access tokens, passwords, and encryption keys are NEVER stored in
 * localStorage, sessionStorage, or persistent chrome.storage.local. Tokens live strictly
 * in volatile background memory (and optional chrome.storage.session).
 */

import type { BrowserAdapter } from './browserAdapter'

export type ExtensionSession = {
  accessToken: string
  expiresAtMs: number
  userId: string
  tenantId: string
  email: string
  stepUpValidUntilMs: number
}

export type ExtensionPreferences = {
  apiBaseUrl: string
  favoriteItemIds: string[]
  recentItemIds: string[]
  clipboardClearSeconds: number
}

const DEFAULT_PREFS: ExtensionPreferences = {
  apiBaseUrl: 'http://127.0.0.1:8000',
  favoriteItemIds: [],
  recentItemIds: [],
  clipboardClearSeconds: 30,
}

const SESSION_KEY = 'rooman_ext_volatile_session'

export class ExtensionSessionStore {
  private session: ExtensionSession | null = null
  private adapter: BrowserAdapter

  constructor(adapter: BrowserAdapter) {
    this.adapter = adapter
  }

  async hydrate(): Promise<void> {
    if (this.session || !this.adapter.storageSession) return
    const raw = await this.adapter.storageSession.get([SESSION_KEY])
    const candidate = raw[SESSION_KEY] as ExtensionSession | undefined
    if (candidate && typeof candidate.expiresAtMs === 'number') {
      if (Date.now() < candidate.expiresAtMs) {
        this.session = candidate
      } else {
        await this.adapter.storageSession.remove([SESSION_KEY])
      }
    }
  }

  getSession(): ExtensionSession | null {
    if (!this.session) return null
    if (Date.now() >= this.session.expiresAtMs) {
      this.session = null
      if (this.adapter.storageSession) {
        void this.adapter.storageSession.remove([SESSION_KEY])
      }
      return null
    }
    return this.session
  }

  async setSession(next: ExtensionSession | null): Promise<void> {
    this.session = next
    if (this.adapter.storageSession) {
      if (next) {
        await this.adapter.storageSession.set({ [SESSION_KEY]: next })
      } else {
        await this.adapter.storageSession.remove([SESSION_KEY])
      }
    }
  }

  async clearSession(): Promise<void> {
    this.session = null
    if (this.adapter.storageSession) {
      await this.adapter.storageSession.remove([SESSION_KEY])
    }
  }

  hasValidStepUp(): boolean {
    const s = this.getSession()
    return Boolean(s && Date.now() < s.stepUpValidUntilMs)
  }

  async getPreferences(): Promise<ExtensionPreferences> {
    const raw = await this.adapter.storageLocal.get([
      'apiBaseUrl',
      'favoriteItemIds',
      'recentItemIds',
      'clipboardClearSeconds',
    ])
    return {
      apiBaseUrl:
        typeof raw.apiBaseUrl === 'string' && raw.apiBaseUrl
          ? raw.apiBaseUrl
          : DEFAULT_PREFS.apiBaseUrl,
      favoriteItemIds: Array.isArray(raw.favoriteItemIds)
        ? (raw.favoriteItemIds as string[])
        : [],
      recentItemIds: Array.isArray(raw.recentItemIds) ? (raw.recentItemIds as string[]) : [],
      clipboardClearSeconds:
        typeof raw.clipboardClearSeconds === 'number'
          ? raw.clipboardClearSeconds
          : DEFAULT_PREFS.clipboardClearSeconds,
    }
  }

  async savePreferences(patch: Partial<ExtensionPreferences>): Promise<ExtensionPreferences> {
    const current = await this.getPreferences()
    const merged: ExtensionPreferences = { ...current, ...patch }
    await this.adapter.storageLocal.set({
      apiBaseUrl: merged.apiBaseUrl,
      favoriteItemIds: merged.favoriteItemIds,
      recentItemIds: merged.recentItemIds,
      clipboardClearSeconds: merged.clipboardClearSeconds,
    })
    return merged
  }

  async recordRecentItem(itemId: string): Promise<void> {
    const prefs = await this.getPreferences()
    const next = [itemId, ...prefs.recentItemIds.filter((id) => id !== itemId)].slice(0, 10)
    await this.savePreferences({ recentItemIds: next })
  }

  async toggleFavorite(itemId: string): Promise<string[]> {
    const prefs = await this.getPreferences()
    const exists = prefs.favoriteItemIds.includes(itemId)
    const next = exists
      ? prefs.favoriteItemIds.filter((id) => id !== itemId)
      : [...prefs.favoriteItemIds, itemId]
    await this.savePreferences({ favoriteItemIds: next })
    return next
  }
}
