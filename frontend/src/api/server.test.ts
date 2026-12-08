import { afterEach, describe, expect, it, vi } from 'vitest'

import { checkServer, isNativeApp, normalizeServerUrl, ServerUrlError } from './server'

describe('normalizeServerUrl', () => {
  it.each([
    ['https://songbook.example.com', 'https://songbook.example.com'],
    ['  https://songbook.example.com/  ', 'https://songbook.example.com'],
    ['songbook.example.com', 'https://songbook.example.com'],
    ['HTTPS://Songbook.Example.com:8443', 'https://songbook.example.com:8443'],
    ['http://localhost:8000', 'http://localhost:8000'],
    ['http://127.0.0.1:8000', 'http://127.0.0.1:8000'],
    ['https://zpěvník.example.cz', 'https://xn--zpvnk-2sa33a.example.cz'],
  ])('accepts %s', (input, expected) => {
    expect(normalizeServerUrl(input)).toBe(expected)
  })

  it.each([
    ['', /Enter the address/],
    ['   ', /Enter the address/],
    ['http://songbook.example.com', /https:\/\//],
    ['ftp://songbook.example.com', /https:\/\//],
    ['https://', /not a valid address/],
    ['https://user:pw@songbook.example.com', /user name and password/],
    ['https://songbook.example.com/songs', /without a path/],
    ['https://songbook.example.com/?x=1', /without a path/],
    ['https://songbook.example.com/#top', /without a path/],
  ])('rejects %j', (input, message) => {
    expect(() => normalizeServerUrl(input)).toThrow(ServerUrlError)
    expect(() => normalizeServerUrl(input)).toThrow(message)
  })
})

describe('checkServer', () => {
  const origin = 'https://songbook.example.com'

  it('calls the health endpoint and accepts an ok answer', async () => {
    const fetchImpl = vi.fn(async () => Response.json({ status: 'ok', version: '1.0.0' }))
    await expect(checkServer(origin, fetchImpl)).resolves.toBeUndefined()
    expect(fetchImpl).toHaveBeenCalledWith(`${origin}/api/health`, expect.anything())
  })

  it('reports a server it cannot reach', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    const fetchImpl = vi.fn(async () => {
      throw new TypeError('Failed to fetch')
    })
    await expect(checkServer(origin, fetchImpl)).rejects.toThrow(/Could not reach/)
  })

  it('reports an error status', async () => {
    const fetchImpl = vi.fn(async () => new Response('nope', { status: 502 }))
    await expect(checkServer(origin, fetchImpl)).rejects.toThrow(/status 502/)
  })

  it('rejects a server that is not Songbook', async () => {
    const fetchImpl = vi.fn(async () => new Response('<html></html>', { status: 200 }))
    await expect(checkServer(origin, fetchImpl)).rejects.toThrow(/does not look like/)
  })
})

describe('isNativeApp', () => {
  afterEach(() => {
    delete (globalThis as { Capacitor?: unknown }).Capacitor
    vi.restoreAllMocks()
  })

  it('is false without the Capacitor bridge', () => {
    expect(isNativeApp()).toBe(false)
  })

  it('follows the Capacitor bridge', () => {
    ;(globalThis as { Capacitor?: unknown }).Capacitor = { isNativePlatform: () => true }
    expect(isNativeApp()).toBe(true)
    ;(globalThis as { Capacitor?: unknown }).Capacitor = { isNativePlatform: () => false }
    expect(isNativeApp()).toBe(false)
  })
})
