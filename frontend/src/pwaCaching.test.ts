import { describe, expect, it } from 'vitest'

import { apiRuntimeCaching } from './pwaCaching'

function cacheFor(href: string): string | undefined {
  const url = new URL(href)
  const match = apiRuntimeCaching.find((entry) => {
    const pattern = entry.urlPattern
    if (typeof pattern !== 'function') throw new Error('Expected a matcher function')
    return pattern({ url, request: new Request(url), sameOrigin: true, event: {} as never })
  })
  return match?.options?.cacheName ?? undefined
}

describe('apiRuntimeCaching', () => {
  it.each([
    ['https://songbook.example.com/api/songs', 'songbook-api-songs'],
    ['https://songbook.example.com/api/songs?page=2', 'songbook-api-songs'],
    ['https://songbook.example.com/api/songs/1234', 'songbook-api-songs'],
    ['http://localhost:5173/api/songbooks/1', 'songbook-api-songbooks'],
    ['https://songbook.example.com/api/artists', 'songbook-api-artists'],
    ['https://songbook.example.com/api/export/song/1/pdf', 'songbook-api-export'],
  ])('caches %s', (href, cacheName) => {
    expect(cacheFor(href)).toBe(cacheName)
  })

  it.each([
    'https://songbook.example.com/api/songsx',
    'https://songbook.example.com/api/settings',
    'https://songbook.example.com/api/auth/login',
    'https://songbook.example.com/songs',
    'https://songbook.example.com/other/api/songs',
  ])('does not cache %s', (href) => {
    expect(cacheFor(href)).toBeUndefined()
  })
})
