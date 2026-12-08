/**
 * The server address used by the Android app.
 *
 * The web app is served by the Songbook server itself, so it calls the API on
 * its own origin. The Android app bundles the web files and runs them from
 * https://localhost, so it must be told where the server lives. The address is
 * kept in localStorage, which survives app updates.
 */

const SERVER_URL_KEY = 'server_url'
const HEALTH_TIMEOUT_MS = 8000
// Plain http is allowed only for a server on the same device, for development.
const LOOPBACK_HOSTS = new Set(['localhost', '127.0.0.1', '[::1]'])

interface CapacitorGlobal {
  isNativePlatform?: () => boolean
}

export class ServerUrlError extends Error {
  constructor(message: string) {
    super(message)
    this.name = 'ServerUrlError'
  }
}

/** True inside the Capacitor app; its native bridge defines `window.Capacitor`. */
export function isNativeApp(): boolean {
  const capacitor = (globalThis as { Capacitor?: CapacitorGlobal }).Capacitor
  return typeof capacitor?.isNativePlatform === 'function' && capacitor.isNativePlatform()
}

/** Turn what the user typed into a server origin, or explain what is wrong. */
export function normalizeServerUrl(input: string): string {
  const text = input.trim()
  if (!text) {
    throw new ServerUrlError('Enter the address of your Songbook server.')
  }
  const withScheme = /^[a-z][a-z0-9+.-]*:\/\//i.test(text) ? text : `https://${text}`
  let url: URL
  try {
    url = new URL(withScheme)
  } catch {
    throw new ServerUrlError(`"${text}" is not a valid address.`)
  }
  if (url.protocol === 'http:' && !LOOPBACK_HOSTS.has(url.hostname)) {
    throw new ServerUrlError('Use an https:// address, so your password is not sent unencrypted.')
  }
  if (url.protocol !== 'https:' && url.protocol !== 'http:') {
    throw new ServerUrlError('Use an https:// address.')
  }
  if (url.username || url.password) {
    throw new ServerUrlError('Remove the user name and password from the address.')
  }
  if (url.pathname !== '/' || url.search || url.hash) {
    throw new ServerUrlError(
      'Enter only the server address, for example https://songbook.example.com, without a path.',
    )
  }
  return url.origin
}

/**
 * Check that a Songbook server answers at `origin`. Throws a ServerUrlError
 * with a message for the user when it does not.
 */
export async function checkServer(origin: string, fetchImpl: typeof fetch = fetch): Promise<void> {
  let response: Response
  try {
    response = await fetchImpl(`${origin}/api/health`, {
      signal: AbortSignal.timeout(HEALTH_TIMEOUT_MS),
    })
  } catch (e: unknown) {
    console.warn(`Health check of ${origin} failed`, e)
    throw new ServerUrlError(
      `Could not reach ${origin}. Check the address and your connection, then try again.`,
    )
  }
  if (!response.ok) {
    throw new ServerUrlError(
      `${origin} answered with status ${response.status}. Is this a Songbook server?`,
    )
  }
  const body: unknown = await response.json().catch(() => null)
  if ((body as { status?: unknown } | null)?.status !== 'ok') {
    throw new ServerUrlError(`${origin} does not look like a Songbook server.`)
  }
}

export function getServerUrl(): string | null {
  return localStorage.getItem(SERVER_URL_KEY)
}

export function setServerUrl(origin: string): void {
  localStorage.setItem(SERVER_URL_KEY, origin)
}

/**
 * The prefix for API paths: empty on the web, where the API shares the app's
 * origin, and the configured server in the Android app.
 */
export function apiBase(): string {
  if (!isNativeApp()) return ''
  const server = getServerUrl()
  if (!server) {
    throw new Error('No server address is set. Enter it on the Server screen in Settings.')
  }
  return server
}
