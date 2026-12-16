/**
 * API communication layer.
 *
 * Security model: the short-lived access token lives ONLY in memory (never localStorage); the
 * long-lived refresh credential is an httpOnly SameSite=Strict cookie the browser sends to
 * /api/v1/auth/*. The tenant is derived server-side from the token and is never chosen here.
 */

export const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://127.0.0.1:8000'

let accessToken: string | null = null
let onSessionLost: () => void = () => undefined

export function setAccessToken(token: string | null): void {
  accessToken = token
}

export function getAccessToken(): string | null {
  return accessToken
}

export function setSessionLostHandler(handler: () => void): void {
  onSessionLost = handler
}

export interface FieldErrorItem {
  field: string
  message: string
}

export class ApiError extends Error {
  readonly status: number
  readonly code: string | undefined
  readonly correlationId: string | undefined
  readonly errors: FieldErrorItem[] | undefined

  constructor(
    status: number,
    message: string,
    code?: string,
    correlationId?: string,
    errors?: FieldErrorItem[],
  ) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.correlationId = correlationId
    this.errors = errors
  }
}

export interface SessionResponse {
  access_token: string
  expires_in: number
  tenant_id: string
  organizations: { tenant_id: string; name: string; slug: string }[]
}

async function toError(response: Response): Promise<ApiError> {
  const correlationId = response.headers.get('X-Correlation-Id') ?? undefined
  let title = response.statusText
  let code: string | undefined
  let errors: FieldErrorItem[] | undefined
  try {
    const problem = (await response.json()) as {
      title?: string
      detail?: string | { msg?: string }[]
      code?: string
      errors?: unknown
    }
    const detail = typeof problem.detail === 'string' ? problem.detail : undefined
    title = detail ?? problem.title ?? title
    code = problem.code
    if (Array.isArray(problem.errors)) {
      const parsed = problem.errors.filter(
        (item): item is FieldErrorItem =>
          typeof item === 'object' &&
          item !== null &&
          typeof (item as { field?: unknown }).field === 'string' &&
          typeof (item as { message?: unknown }).message === 'string',
      )
      if (parsed.length > 0) errors = parsed
    }
  } catch {
    /* non-JSON error body */
  }
  return new ApiError(response.status, title, code, correlationId, errors)
}

let refreshing: Promise<boolean> | null = null

/**
 * Serialises refresh rotations across browser tabs (Web Locks). The server treats any replay of
 * an already-rotated refresh credential as theft and revokes the session, so two tabs that rotate
 * at the same moment with the same cookie would log each other out. Under the lock, the second
 * tab starts only after the first tab's response has updated the shared cookie jar and therefore
 * presents the new credential. Browsers without Web Locks fall back to per-tab single-flight.
 */
async function withCrossTabLock<T>(task: () => Promise<T>): Promise<T> {
  const locks = typeof navigator === 'undefined' ? undefined : navigator.locks
  return locks ? await locks.request('rooman-trust-refresh', task) : await task()
}

/** Single-flight refresh so concurrent 401s trigger exactly one rotation. */
export function refreshSession(): Promise<boolean> {
  refreshing ??= withCrossTabLock(async () => {
    try {
      const response = await fetch(`${API_BASE_URL}/api/v1/auth/refresh`, {
        method: 'POST',
        credentials: 'include',
        headers: { Accept: 'application/json' },
      })
      if (!response.ok) {
        accessToken = null
        return false
      }
      accessToken = ((await response.json()) as SessionResponse).access_token
      return true
    } catch {
      accessToken = null
      return false
    }
  }).finally(() => {
    refreshing = null
  })
  return refreshing
}

async function send(path: string, init: RequestInit): Promise<Response> {
  const headers = new Headers(init.headers)
  headers.set('Accept', 'application/json')
  if (init.body !== undefined && !(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  if (accessToken) headers.set('Authorization', `Bearer ${accessToken}`)
  return fetch(`${API_BASE_URL}${path}`, { ...init, headers, credentials: 'include' })
}

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response = await send(path, init)
  if (response.status === 401 && accessToken !== null && !path.startsWith('/api/v1/auth/')) {
    if (await refreshSession()) {
      response = await send(path, init)
    } else {
      onSessionLost()
    }
  }
  if (!response.ok) throw await toError(response)
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

export const postJson = <T>(path: string, body?: unknown): Promise<T> =>
  apiFetch<T>(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) })

export interface Meta {
  service: string
  version: string
  environment: string
}

export const getMeta = (): Promise<Meta> => apiFetch<Meta>('/api/v1/meta')
