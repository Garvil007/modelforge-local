import type { ApiErrorBody } from './types'

const DEFAULT_LOCAL_AGENT_URL = 'http://127.0.0.1:8420'

/** The local agent's address. Defaults to its own documented default port (see
 * `apps/api/app/config.py`'s `agent_port`); overridden by `VITE_API_BASE_URL` for the
 * legacy same-origin-proxy dev setup, and at runtime once the user pairs with an agent
 * running on a different port (see `../agent/agentClient.ts`'s `setAgentBaseUrl`). */
let BASE_URL = import.meta.env.VITE_API_BASE_URL ?? DEFAULT_LOCAL_AGENT_URL

export function setApiBaseUrl(url: string): void {
  BASE_URL = url
}

export function getApiBaseUrl(): string {
  return BASE_URL
}

export class ApiError extends Error {
  status: number
  code: string

  constructor(status: number, code: string, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
  }
}

let authToken: string | null = null
export function setAuthToken(token: string | null): void {
  authToken = token
}

function authHeaders(): Record<string, string> {
  return authToken ? { Authorization: `Bearer ${authToken}` } : {}
}

async function toApiError(response: Response): Promise<ApiError> {
  try {
    const body = (await response.json()) as ApiErrorBody
    return new ApiError(response.status, body.error.code, body.error.message)
  } catch {
    return new ApiError(response.status, 'unknown_error', response.statusText)
  }
}

export interface RequestOptions {
  signal?: AbortSignal
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`${BASE_URL}${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...authHeaders(), ...init.headers },
  })
  if (!response.ok) throw await toApiError(response)
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

export const apiClient = {
  get<T>(path: string, options?: RequestOptions): Promise<T> {
    return request<T>(path, { method: 'GET', signal: options?.signal })
  },
  post<T>(path: string, body?: unknown, options?: RequestOptions): Promise<T> {
    return request<T>(path, {
      method: 'POST',
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: options?.signal,
    })
  },
  put<T>(path: string, body?: unknown, options?: RequestOptions): Promise<T> {
    return request<T>(path, {
      method: 'PUT',
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: options?.signal,
    })
  },
  delete<T>(path: string, body?: unknown, options?: RequestOptions): Promise<T> {
    return request<T>(path, {
      method: 'DELETE',
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: options?.signal,
    })
  },
  /** Raw (non-JSON) request for S3-style part uploads — returns the `Response` so callers can
   * read headers like `ETag`, and never tries to parse a body. */
  async putRaw(path: string, body: Blob, options?: RequestOptions): Promise<Response> {
    const response = await fetch(`${BASE_URL}${path}`, {
      method: 'PUT',
      body,
      signal: options?.signal,
    })
    if (!response.ok) throw await toApiError(response)
    return response
  },
  /** PUTs a part directly to a presigned S3 URL — no base URL, no auth header (the
   * signature in the URL is the auth), and the body never touches our API at all. */
  async putPresigned(url: string, body: Blob, options?: RequestOptions): Promise<Response> {
    const response = await fetch(url, { method: 'PUT', body, signal: options?.signal })
    if (!response.ok) {
      throw new ApiError(
        response.status,
        'upload_failed',
        `Part upload failed (${response.status}).`,
      )
    }
    return response
  },
}
