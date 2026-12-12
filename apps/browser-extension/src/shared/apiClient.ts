/**
 * Extension-to-Rooman Trust API client.
 * Never logs credentials, tokens, or revealed secrets.
 */

import type { VaultItemSummary } from './origin'

export class ExtensionApiError extends Error {
  status: number
  code?: string

  constructor(status: number, message: string, code?: string) {
    super(message)
    this.status = status
    this.code = code
  }
}

export class TrustExtensionApiClient {
  private fetchImpl: typeof fetch

  constructor(fetchImpl: typeof fetch = globalThis.fetch.bind(globalThis)) {
    this.fetchImpl = fetchImpl
  }

  private async request<T>(
    baseUrl: string,
    path: string,
    init: RequestInit = {},
    token?: string,
  ): Promise<T> {
    const cleanBase = baseUrl.replace(/\/+$/, '')
    const headers = new Headers(init.headers)
    if (token) headers.set('Authorization', `Bearer ${token}`)
    if (init.body && !headers.has('Content-Type')) {
      headers.set('Content-Type', 'application/json')
    }

    const resp = await this.fetchImpl(`${cleanBase}${path}`, {
      ...init,
      headers,
      cache: 'no-store',
    })
    if (!resp.ok) {
      let detail = `HTTP ${resp.status}`
      let code: string | undefined
      try {
        const body = (await resp.json()) as { detail?: string; code?: string; title?: string }
        detail = body.detail || body.title || detail
        code = body.code
      } catch {
        // ignore JSON parse errors
      }
      throw new ExtensionApiError(resp.status, detail, code)
    }
    if (resp.status === 204) return undefined as T
    return (await resp.json()) as T
  }

  async login(
    baseUrl: string,
    email: string,
    password: string,
    totpCode?: string,
  ): Promise<{
    access_token: string
    expires_in: number
    user_id: string
    tenant_id: string
  }> {
    return this.request(baseUrl, '/api/v1/auth/login', {
      method: 'POST',
      body: JSON.stringify({
        email,
        password,
        ...(totpCode ? { totp_code: totpCode } : {}),
      }),
    })
  }

  async stepUp(
    baseUrl: string,
    token: string,
    body: { password?: string; totp_code?: string },
  ): Promise<{ step_up_valid: boolean; expires_at: string }> {
    return this.request(
      baseUrl,
      '/api/v1/auth/step-up',
      { method: 'POST', body: JSON.stringify(body) },
      token,
    )
  }

  async logout(baseUrl: string, token: string): Promise<void> {
    await this.request(baseUrl, '/api/v1/auth/logout', { method: 'POST' }, token)
  }

  async listVaultItems(
    baseUrl: string,
    token: string,
    params: { status?: string; limit?: number } = {},
  ): Promise<{ items: VaultItemSummary[] }> {
    const sp = new URLSearchParams()
    if (params.status) sp.set('status', params.status)
    if (params.limit) sp.set('limit', String(params.limit))
    const qs = sp.toString()
    return this.request(baseUrl, `/api/v1/vault/items${qs ? `?${qs}` : ''}`, {}, token)
  }

  async revealVaultItem(
    baseUrl: string,
    token: string,
    itemId: string,
    justification: string,
  ): Promise<{ secret: string; key_ref: string }> {
    return this.request(
      baseUrl,
      `/api/v1/vault/items/${itemId}/reveal`,
      { method: 'POST', body: JSON.stringify({ justification }) },
      token,
    )
  }

  async createVaultItem(
    baseUrl: string,
    token: string,
    body: {
      kind: 'credential'
      name: string
      secret_value: string
      description?: string
      tags?: string[]
    },
  ): Promise<VaultItemSummary> {
    return this.request(
      baseUrl,
      '/api/v1/vault/items',
      { method: 'POST', body: JSON.stringify(body) },
      token,
    )
  }

  async rotateVaultItem(
    baseUrl: string,
    token: string,
    itemId: string,
    secretValue: string,
  ): Promise<VaultItemSummary> {
    return this.request(
      baseUrl,
      `/api/v1/vault/items/${itemId}/rotate`,
      { method: 'POST', body: JSON.stringify({ secret_value: secretValue }) },
      token,
    )
  }

  async generatePassword(
    baseUrl: string,
    token: string,
    body: {
      length?: number
      include_upper?: boolean
      include_lower?: boolean
      include_digits?: boolean
      include_symbols?: boolean
      exclude_ambiguous?: boolean
    },
  ): Promise<{ password: string; score: number; label: string; is_weak: boolean }> {
    return this.request(
      baseUrl,
      '/api/v1/vault/generate-password',
      { method: 'POST', body: JSON.stringify(body) },
      token,
    )
  }

  async getVaultHealth(
    baseUrl: string,
    token: string,
  ): Promise<{
    health_score: number
    weak_count: number
    reused_count: number
    breached_count: number
    rotation_due_count: number
  }> {
    return this.request(baseUrl, '/api/v1/vault/health', {}, token)
  }

  async recordAutofillAudit(
    baseUrl: string,
    token: string,
    itemId: string,
    origin: string,
    actionType: 'autofill' | 'clipboard_copy',
  ): Promise<void> {
    await this.request(
      baseUrl,
      `/api/v1/vault/items/${itemId}/autofill-audit`,
      {
        method: 'POST',
        body: JSON.stringify({ origin, action_type: actionType }),
      },
      token,
    )
  }
}
