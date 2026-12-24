import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError, apiGet } from './client'

function respond(status: number, body: string, statusText = '') {
  vi.mocked(fetch).mockResolvedValue(new Response(body, { status, statusText }))
}

beforeEach(() => {
  const storage = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => storage.get(key) ?? null,
    setItem: (key: string, value: string) => storage.set(key, value),
    removeItem: (key: string) => storage.delete(key),
  })
  vi.stubGlobal('window', { location: { origin: 'http://localhost', pathname: '/login' } })
  vi.stubGlobal('fetch', vi.fn())
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('API errors', () => {
  it('carry the status, the detail and the sync error code', async () => {
    respond(410, JSON.stringify({ detail: 'Cursor is no longer valid.', code: 'cursor_reset' }))

    const error = await apiGet('/api/sync/changes').catch((e: unknown) => e)

    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({
      message: 'Cursor is no longer valid.',
      status: 410,
      code: 'cursor_reset',
    })
  })

  it('fall back to the status text when the body is not JSON', async () => {
    respond(502, '<html>Bad gateway</html>', 'Bad Gateway')

    await expect(apiGet('/api/songs')).rejects.toMatchObject({
      message: 'Bad Gateway',
      status: 502,
      code: null,
    })
  })

  it('name the status when the detail is not a message', async () => {
    respond(422, JSON.stringify({ detail: [{ loc: ['query', 'limit'] }] }))

    await expect(apiGet('/api/songs')).rejects.toMatchObject({
      message: 'Request failed: 422',
      status: 422,
    })
  })
})
