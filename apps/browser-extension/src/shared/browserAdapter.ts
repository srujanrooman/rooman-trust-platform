/**
 * Cross-browser WebExtension adapter (Chromium MV3 + future Firefox WebExtension support).
 */

export interface BrowserStorageArea {
  get(keys: string[]): Promise<Record<string, unknown>>
  set(items: Record<string, unknown>): Promise<void>
  remove(keys: string[]): Promise<void>
}

export interface BrowserAdapter {
  storageLocal: BrowserStorageArea
  storageSession: BrowserStorageArea | null
  sendMessage<T = unknown>(message: unknown): Promise<T>
  openTab(url: string): Promise<void>
}

declare const chrome:
  | {
      storage?: {
        local?: BrowserStorageArea
        session?: BrowserStorageArea
      }
      runtime?: {
        sendMessage: (msg: unknown) => Promise<unknown>
      }
      tabs?: {
        create: (opts: { url: string }) => Promise<unknown>
      }
    }
  | undefined

export function createBrowserAdapter(): BrowserAdapter {
  const memoryFallback = new Map<string, unknown>()
  const fallbackArea: BrowserStorageArea = {
    async get(keys: string[]) {
      const out: Record<string, unknown> = {}
      for (const k of keys) {
        if (memoryFallback.has(k)) out[k] = memoryFallback.get(k)
      }
      return out
    },
    async set(items: Record<string, unknown>) {
      for (const [k, v] of Object.entries(items)) memoryFallback.set(k, v)
    },
    async remove(keys: string[]) {
      for (const k of keys) memoryFallback.delete(k)
    },
  }

  return {
    storageLocal: chrome?.storage?.local ?? fallbackArea,
    storageSession: chrome?.storage?.session ?? null,
    async sendMessage<T = unknown>(message: unknown): Promise<T> {
      if (chrome?.runtime?.sendMessage) {
        return (await chrome.runtime.sendMessage(message)) as T
      }
      throw new Error('Extension runtime unavailable')
    },
    async openTab(url: string): Promise<void> {
      if (chrome?.tabs?.create) {
        await chrome.tabs.create({ url })
      }
    },
  }
}
