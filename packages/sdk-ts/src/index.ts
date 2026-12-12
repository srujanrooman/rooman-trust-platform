export class RoomanVaultError extends Error {
  status: number
  code?: string

  constructor(status: number, message: string, code?: string) {
    super(message)
    this.status = status
    this.code = code
  }
}

export type VaultItem = {
  id: string
  kind: string
  name: string
  description: string | null
  tags: string[]
  status: string
  key_ref: string
}

export type ClientOptions = {
  accessToken?: string
  apiKey?: string
  fetchImpl?: typeof fetch
}

export class RoomanVaultClient {
  readonly baseUrl: string
  private accessToken?: string
  private apiKey?: string
  private fetchImpl: typeof fetch

  constructor(baseUrl: string, opts: ClientOptions = {}) {
    this.baseUrl = baseUrl.replace(/\/+$/, '')
    this.accessToken = opts.accessToken
    this.apiKey = opts.apiKey
    this.fetchImpl = opts.fetchImpl ?? globalThis.fetch.bind(globalThis)
  }

  private async request<T>(
    method: string,
    path: string,
    body?: unknown,
    signal?: AbortSignal,
  ): Promise<T> {
    const headers: Record<string, string> = { Accept: 'application/json' }
    if (this.accessToken) headers['Authorization'] = `Bearer ${this.accessToken}`
    else if (this.apiKey) headers['X-API-Key'] = this.apiKey
    if (body !== undefined) headers['Content-Type'] = 'application/json'

    const resp = await this.fetchImpl(`${this.baseUrl}${path}`, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal,
    })
    if (!resp.ok) {
      let detail = `HTTP ${resp.status}`
      let code: string | undefined
      try {
        const err = (await resp.json()) as { detail?: string; title?: string; code?: string }
        detail = err.detail || err.title || detail
        code = err.code
      } catch {
        // ignore parse errors
      }
      throw new RoomanVaultError(resp.status, detail, code)
    }
    if (resp.status === 204) return undefined as T
    return (await resp.json()) as T
  }

  async login(
    email: string,
    password: string,
    totpCode?: string,
    signal?: AbortSignal,
  ): Promise<{ access_token: string; tenant_id: string }> {
    const res = await this.request<{ access_token: string; tenant_id: string }>(
      'POST',
      '/api/v1/auth/login',
      { email, password, ...(totpCode ? { totp_code: totpCode } : {}) },
      signal,
    )
    this.accessToken = res.access_token
    return res
  }

  async logout(signal?: AbortSignal): Promise<void> {
    if (this.accessToken) {
      try {
        await this.request('POST', '/api/v1/auth/logout', undefined, signal)
      } finally {
        this.accessToken = undefined
      }
    }
  }

  listItems(signal?: AbortSignal): Promise<{ items: VaultItem[] }> {
    return this.request('GET', '/api/v1/vault/items?limit=100', undefined, signal)
  }

  createItem(
    body: {
      kind: string
      name: string
      secret_value: string
      description?: string
      tags?: string[]
    },
    signal?: AbortSignal,
  ): Promise<VaultItem> {
    return this.request('POST', '/api/v1/vault/items', body, signal)
  }

  revealItem(
    itemId: string,
    justification: string,
    signal?: AbortSignal,
  ): Promise<{ secret: string; key_ref: string }> {
    return this.request(
      'POST',
      `/api/v1/vault/items/${itemId}/reveal`,
      { justification },
      signal,
    )
  }

  generatePassword(
    length = 20,
    signal?: AbortSignal,
  ): Promise<{ password: string; score: number; label: string }> {
    return this.request('POST', '/api/v1/vault/generate-password', { length }, signal)
  }

  getHealth(signal?: AbortSignal): Promise<{ health_score: number }> {
    return this.request('GET', '/api/v1/vault/health', undefined, signal)
  }

  listSecurityEvents(signal?: AbortSignal): Promise<{ items: unknown[] }> {
    return this.request('GET', '/api/v1/security-audit/events?limit=50', undefined, signal)
  }

  createApiKey(
    name: string,
    scopes: string[],
    signal?: AbortSignal,
  ): Promise<{ id: string; api_key: string }> {
    return this.request('POST', '/api/v1/integrations/api-keys', { name, scopes }, signal)
  }
}
