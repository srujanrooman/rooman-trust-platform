/**
 * Strict origin validation, Vault item matching, and deceptive-form/frame guards.
 */

export type VaultItemSummary = {
  id: string
  kind: string
  name: string
  description: string | null
  tags: string[]
  status: string
  rotation_due_on: string | null
  strength_score?: number | null
  is_weak?: boolean
  is_breached?: boolean
}

export function parseStrictOrigin(rawUrl: string): string | null {
  try {
    const parsed = new URL(rawUrl)
    const isLocalDev =
      parsed.protocol === 'http:' &&
      (parsed.hostname === 'localhost' || parsed.hostname === '127.0.0.1')
    if (parsed.protocol !== 'https:' && !isLocalDev) {
      return null
    }
    return parsed.origin.toLowerCase()
  } catch {
    return null
  }
}

export function matchItemToOrigin(item: VaultItemSummary, pageOrigin: string): boolean {
  const cleanOrigin = parseStrictOrigin(pageOrigin)
  if (!cleanOrigin || item.status !== 'active') return false
  const hostname = new URL(cleanOrigin).hostname.toLowerCase()

  for (const rawTag of item.tags ?? []) {
    const tag = rawTag.trim().toLowerCase()
    if (tag === `origin:${cleanOrigin}` || tag === `url:${cleanOrigin}`) {
      return true
    }
    if (tag === `domain:${hostname}`) {
      return true
    }
  }
  return false
}

export function isFormActionSafe(
  formAction: string | null | undefined,
  pageOrigin: string,
): boolean {
  const cleanPageOrigin = parseStrictOrigin(pageOrigin)
  if (!cleanPageOrigin) return false
  if (!formAction || formAction.trim() === '' || formAction.startsWith('/')) {
    return true
  }
  const actionOrigin = parseStrictOrigin(formAction)
  return actionOrigin === cleanPageOrigin
}

export function isElementVisible(el: HTMLElement): boolean {
  if (el.hasAttribute('hidden')) return false
  const inputType = el.getAttribute('type')?.toLowerCase()
  if (inputType === 'hidden') return false
  const style = el.ownerDocument.defaultView?.getComputedStyle(el)
  if (style) {
    if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') {
      return false
    }
  }
  return true
}

export function isTopLevelWindow(win: Window): boolean {
  try {
    return win.top === win.self
  } catch {
    return false
  }
}
