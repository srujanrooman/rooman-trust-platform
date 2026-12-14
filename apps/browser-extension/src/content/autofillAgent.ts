/**
 * Content script for login & password-change form detection, explicit user-confirmed autofill,
 * and post-submission password capture prompts.
 */

import {
  isElementVisible,
  isFormActionSafe,
  isTopLevelWindow,
  parseStrictOrigin,
  type VaultItemSummary,
} from '../shared/origin'

export type DetectedLoginForm = {
  form: HTMLFormElement
  usernameInput: HTMLInputElement | null
  passwordInputs: HTMLInputElement[]
  isPasswordChange: boolean
}

export function detectLoginForms(doc: Document, win: Window): DetectedLoginForm[] {
  if (!isTopLevelWindow(win)) return []
  const pageOrigin = parseStrictOrigin(win.location.href)
  if (!pageOrigin) return []

  const results: DetectedLoginForm[] = []
  const forms = Array.from(doc.querySelectorAll('form'))
  for (const form of forms) {
    if (!isFormActionSafe(form.getAttribute('action'), pageOrigin)) {
      continue
    }
    const pwInputs = Array.from(
      form.querySelectorAll<HTMLInputElement>('input[type="password"]'),
    ).filter((el) => isElementVisible(el) && !el.disabled && !el.readOnly)
    if (pwInputs.length === 0) continue

    const userInput =
      Array.from(
        form.querySelectorAll<HTMLInputElement>(
          'input[type="email"], input[type="text"], input[autocomplete="username"], input[name*="user" i], input[name*="email" i]',
        ),
      ).find((el) => isElementVisible(el) && !el.disabled && !el.readOnly) ?? null

    results.push({
      form,
      usernameInput: userInput,
      passwordInputs: pwInputs,
      isPasswordChange: pwInputs.length >= 2,
    })
  }
  return results
}

export function applyAuthorizedAutofill(
  detected: DetectedLoginForm,
  username: string,
  secret: string,
): void {
  if (detected.usernameInput && username) {
    detected.usernameInput.value = username
    detected.usernameInput.dispatchEvent(new Event('input', { bubbles: true }))
    detected.usernameInput.dispatchEvent(new Event('change', { bubbles: true }))
  }
  const targetPw = detected.passwordInputs[0]
  if (targetPw) {
    targetPw.value = secret
    targetPw.dispatchEvent(new Event('input', { bubbles: true }))
    targetPw.dispatchEvent(new Event('change', { bubbles: true }))
  }
}

export function mountAutofillPrompt(
  doc: Document,
  detected: DetectedLoginForm,
  matches: VaultItemSummary[],
  onSelect: (item: VaultItemSummary) => Promise<void>,
): HTMLElement {
  const host = doc.createElement('div')
  host.setAttribute('data-rooman-vault-prompt', 'true')
  const shadow = host.attachShadow({ mode: 'closed' })

  const panel = doc.createElement('div')
  panel.style.cssText =
    'position:fixed;bottom:16px;right:16px;z-index:2147483647;background:#1a1c1e;color:#ffffff;' +
    'border-radius:16px;padding:14px 16px;font-family:system-ui,sans-serif;font-size:13px;' +
    'box-shadow:0 12px 32px rgba(0,0,0,0.32);max-width:320px;'

  const title = doc.createElement('div')
  title.textContent = 'Rooman Trust Vault · Authorize Autofill'
  title.style.cssText = 'font-weight:600;margin-bottom:8px;'
  panel.appendChild(title)

  for (const item of matches) {
    const btn = doc.createElement('button')
    btn.type = 'button'
    btn.textContent = `Fill ${item.name}`
    btn.style.cssText =
      'display:block;width:100%;text-align:left;margin-top:6px;padding:8px 10px;' +
      'border-radius:999px;border:1px solid #4ebf5b;background:#2d7a3e;color:#fff;cursor:pointer;'
    btn.addEventListener('click', () => {
      void onSelect(item)
      host.remove()
    })
    panel.appendChild(btn)
  }

  const dismiss = doc.createElement('button')
  dismiss.type = 'button'
  dismiss.textContent = 'Dismiss'
  dismiss.style.cssText =
    'margin-top:8px;background:transparent;border:none;color:#d4d4d8;cursor:pointer;font-size:12px;'
  dismiss.addEventListener('click', () => host.remove())
  panel.appendChild(dismiss)

  shadow.appendChild(panel)
  doc.body.appendChild(host)
  return host
}

export function attachCapturePromptOnSubmit(
  doc: Document,
  win: Window,
  detected: DetectedLoginForm,
  onSaveRequested: (payload: {
    origin: string
    username: string
    password: string
    isPasswordChange: boolean
  }) => Promise<void>,
): void {
  detected.form.addEventListener('submit', () => {
    const origin = parseStrictOrigin(win.location.href)
    const password = detected.passwordInputs[detected.passwordInputs.length - 1]?.value ?? ''
    const username = detected.usernameInput?.value ?? ''
    if (!origin || !password) return

    const host = doc.createElement('div')
    host.setAttribute('data-rooman-vault-capture', 'true')
    const shadow = host.attachShadow({ mode: 'closed' })
    const box = doc.createElement('div')
    box.style.cssText =
      'position:fixed;top:16px;right:16px;z-index:2147483647;background:#1a1c1e;color:#fff;' +
      'border-radius:16px;padding:14px 16px;font-family:system-ui,sans-serif;font-size:13px;'
    const msg = doc.createElement('div')
    msg.textContent = detected.isPasswordChange
      ? 'Update saved password in Rooman Trust Vault?'
      : 'Save new credential to Rooman Trust Vault?'
    box.appendChild(msg)

    const saveBtn = doc.createElement('button')
    saveBtn.type = 'button'
    saveBtn.textContent = detected.isPasswordChange ? 'Confirm Update' : 'Confirm Save'
    saveBtn.style.cssText =
      'margin-top:8px;margin-right:8px;padding:6px 12px;border-radius:999px;' +
      'background:#2d7a3e;color:#fff;border:none;cursor:pointer;'
    saveBtn.addEventListener('click', () => {
      void onSaveRequested({
        origin,
        username,
        password,
        isPasswordChange: detected.isPasswordChange,
      })
      host.remove()
    })
    box.appendChild(saveBtn)

    const cancelBtn = doc.createElement('button')
    cancelBtn.type = 'button'
    cancelBtn.textContent = 'Not Now'
    cancelBtn.style.cssText =
      'margin-top:8px;padding:6px 12px;border-radius:999px;background:#3f3f46;color:#fff;border:none;cursor:pointer;'
    cancelBtn.addEventListener('click', () => host.remove())
    box.appendChild(cancelBtn)

    shadow.appendChild(box)
    doc.body.appendChild(host)
  })
}
