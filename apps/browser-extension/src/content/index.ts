import type { ExtensionMessage } from '../background/serviceWorker'
import { parseStrictOrigin, type VaultItemSummary } from '../shared/origin'
import {
  applyAuthorizedAutofill,
  attachCapturePromptOnSubmit,
  detectLoginForms,
  mountAutofillPrompt,
} from './autofillAgent'

declare const chrome:
  | {
      runtime?: {
        sendMessage: (
          msg: ExtensionMessage,
        ) => Promise<{ ok: boolean; data?: unknown; error?: string }>
      }
    }
  | undefined

async function sendBg<T>(msg: ExtensionMessage): Promise<T> {
  if (!chrome?.runtime?.sendMessage) throw new Error('Runtime unavailable')
  const res = await chrome.runtime.sendMessage(msg)
  if (!res?.ok) throw new Error(res?.error || 'Extension error')
  return res.data as T
}

async function init(): Promise<void> {
  const origin = parseStrictOrigin(window.location.href)
  if (!origin) return
  const detectedForms = detectLoginForms(document, window)
  if (detectedForms.length === 0) return

  let matches: VaultItemSummary[] = []
  try {
    const res = await sendBg<{ items: VaultItemSummary[] }>({
      type: 'EXT_FIND_MATCHES',
      origin,
    })
    matches = res.items ?? []
  } catch {
    matches = []
  }

  for (const formCtx of detectedForms) {
    if (matches.length > 0) {
      mountAutofillPrompt(document, formCtx, matches, async (item) => {
        const fill = await sendBg<{ username: string; secret: string }>({
          type: 'EXT_AUTHORIZE_AUTOFILL',
          itemId: item.id,
          origin,
        })
        applyAuthorizedAutofill(formCtx, fill.username, fill.secret)
      })
    }

    attachCapturePromptOnSubmit(document, window, formCtx, async (capture) => {
      if (capture.isPasswordChange && matches[0]) {
        await sendBg({
          type: 'EXT_CAPTURE_UPDATE',
          itemId: matches[0].id,
          origin: capture.origin,
          password: capture.password,
        })
      } else {
        await sendBg({
          type: 'EXT_CAPTURE_SAVE',
          origin: capture.origin,
          name: new URL(capture.origin).hostname,
          username: capture.username,
          password: capture.password,
        })
      }
    })
  }
}

void init()
