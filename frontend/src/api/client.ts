import { apiBase } from './server'

interface RequestOptions {
  method?: string
  body?: unknown
  headers?: Record<string, string>
  params?: Record<string, string | number | undefined>
}

function buildUrl(path: string, params?: Record<string, string | number | undefined>): string {
  const url = new URL(`${apiBase()}${path}`, window.location.origin)
  if (params) {
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== '') url.searchParams.set(k, String(v))
    })
  }
  return url.toString()
}

/**
 * A failed API response. `status` and `code` let callers react to one kind of
 * failure, such as the sync API's `410 cursor_reset`, without parsing the
 * message.
 */
export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code: string | null = null,
  ) {
    super(message)
    this.name = 'ApiError'
  }
}

async function responseError(response: Response): Promise<ApiError> {
  // Error pages from a proxy are not JSON; the status text still says what failed.
  const body = (await response.json().catch(() => ({ detail: response.statusText }))) as {
    detail?: unknown
    code?: unknown
  } | null
  const detail = typeof body?.detail === 'string' && body.detail ? body.detail : null
  const code = typeof body?.code === 'string' ? body.code : null
  return new ApiError(detail ?? `Request failed: ${response.status}`, response.status, code)
}

function getToken(): string | null {
  try {
    const raw = localStorage.getItem('auth')
    if (raw) {
      const token = (JSON.parse(raw) as { accessToken?: string | null } | null)?.accessToken
      // An empty token means signed out, like none at all.
      return token || null
    }
  } catch {}
  return null
}

function handleUnauthorized(requestToken: string | null): void {
  // A late 401 from an old request must not clear a newer token (e.g. the user
  // just logged in again). Only clear if the failed request used the current one.
  if (getToken() !== requestToken) return
  localStorage.removeItem('auth')
  if (window.location.pathname !== '/login') {
    window.location.assign('/login')
  }
}

export async function apiDownload(path: string, init: RequestInit = {}): Promise<Blob> {
  const requestToken = getToken()
  const headers: Record<string, string> = {
    ...(init.headers as Record<string, string> | undefined),
  }
  if (requestToken) {
    headers.Authorization = `Bearer ${requestToken}`
  }
  const response = await fetch(buildUrl(path), { ...init, headers })
  if (!response.ok) {
    if (response.status === 401) {
      handleUnauthorized(requestToken)
    }
    throw await responseError(response)
  }
  return response.blob()
}

export async function apiUpload<T>(path: string, body: FormData): Promise<T> {
  const requestToken = getToken()
  const headers: Record<string, string> = {}
  if (requestToken) {
    headers.Authorization = `Bearer ${requestToken}`
  }
  const response = await fetch(buildUrl(path), {
    method: 'POST',
    headers,
    body,
  })
  if (!response.ok) {
    if (response.status === 401) {
      handleUnauthorized(requestToken)
    }
    throw await responseError(response)
  }
  const text = await response.text()
  return (text ? JSON.parse(text) : undefined) as T
}

/** Download a protected file without opening a tab. */
export async function downloadFile(
  path: string,
  filename: string,
  init: RequestInit = {},
): Promise<void> {
  saveBlob(await apiDownload(path, init), filename)
}

/** Save data the app already holds, such as an exported score, as a file. */
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  setTimeout(() => {
    URL.revokeObjectURL(url)
  }, 60_000)
}

/** Download a protected file and open it in a new tab (e.g. a PDF). */
export async function openFile(path: string, init: RequestInit = {}): Promise<void> {
  // Open the tab synchronously, while the click still counts as user activation.
  const tab = window.open('', '_blank')
  if (!tab) {
    throw new Error('Pop-up blocked. Allow pop-ups for this site and try again.')
  }
  try {
    const blob = await apiDownload(path, init)
    const url = URL.createObjectURL(blob)
    tab.location.href = url
    // Keep the URL alive long enough for the new tab to load it.
    setTimeout(() => {
      URL.revokeObjectURL(url)
    }, 60_000)
  } catch (e) {
    tab.close()
    throw e
  }
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = 'GET', body, headers = {}, params } = options
  const requestToken = getToken()

  const fetchHeaders: Record<string, string> = {
    'Content-Type': 'application/json',
    ...headers,
  }
  if (requestToken) {
    fetchHeaders.Authorization = `Bearer ${requestToken}`
  }

  const response = await fetch(buildUrl(path, params), {
    method,
    headers: fetchHeaders,
    body: body ? (typeof body === 'string' ? body : JSON.stringify(body)) : undefined,
  })

  if (!response.ok) {
    if (response.status === 401 && !path.startsWith('/api/auth/login')) {
      handleUnauthorized(requestToken)
    }
    throw await responseError(response)
  }

  const text = await response.text()
  if (!text) return undefined as T
  return JSON.parse(text)
}

export function apiGet<T>(
  path: string,
  params?: Record<string, string | number | undefined>,
): Promise<T> {
  return apiRequest<T>(path, { params })
}

export interface ResponseWithHeaders<T> {
  data: T
  headers: Headers
}

export async function apiGetWithHeaders<T>(
  path: string,
  params?: Record<string, string | number | undefined>,
): Promise<ResponseWithHeaders<T>> {
  const requestToken = getToken()
  const headers: Record<string, string> = {}
  if (requestToken) {
    headers.Authorization = `Bearer ${requestToken}`
  }
  const response = await fetch(buildUrl(path, params), { headers })
  if (!response.ok) {
    if (response.status === 401) {
      handleUnauthorized(requestToken)
    }
    throw await responseError(response)
  }
  const text = await response.text()
  return {
    data: (text ? JSON.parse(text) : undefined) as T,
    headers: response.headers,
  }
}

export function apiPost<T>(path: string, body?: unknown, contentType?: string): Promise<T> {
  const headers: Record<string, string> = {}
  if (contentType) {
    headers['Content-Type'] = contentType
  }
  return apiRequest<T>(path, { method: 'POST', body, headers })
}

export function apiPut<T>(path: string, body?: unknown): Promise<T> {
  return apiRequest<T>(path, { method: 'PUT', body })
}

export function apiDelete<T>(path: string): Promise<T> {
  return apiRequest<T>(path, { method: 'DELETE' })
}
