/**
 * API communication layer. Authentication integration point: `getAccessToken` is a stub until
 * Step 13 wires OIDC. The tenant is derived server-side from the token, never chosen here.
 */

export const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000'

let getAccessToken: () => string | null = () => null

export function setAccessTokenProvider(provider: () => string | null): void {
  getAccessToken = provider
}

export class ApiError extends Error {
  readonly status: number
  readonly code: string | undefined
  readonly correlationId: string | undefined

  constructor(status: number, message: string, code?: string, correlationId?: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.correlationId = correlationId
  }
}

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  headers.set('Accept', 'application/json')
  const token = getAccessToken()
  if (token) headers.set('Authorization', `Bearer ${token}`)

  const response = await fetch(`${API_BASE_URL}${path}`, { ...init, headers })
  const correlationId = response.headers.get('X-Correlation-Id') ?? undefined
  if (!response.ok) {
    let title = response.statusText
    let code: string | undefined
    try {
      const problem = (await response.json()) as { title?: string; detail?: string; code?: string }
      title = problem.title ?? problem.detail ?? title
      code = problem.code
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(response.status, title, code, correlationId)
  }
  return (await response.json()) as T
}

export interface Meta {
  service: string
  version: string
  environment: string
}

export const getMeta = (): Promise<Meta> => apiFetch<Meta>('/api/v1/meta')
