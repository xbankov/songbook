import type { RuntimeCaching } from 'workbox-build'

/**
 * Service worker caching for API responses, used by vite.config.ts.
 *
 * The matchers compare the URL path, not the whole URL: Workbox tests a
 * RegExp against the full address, and the Android app calls its server on
 * another origin. Each matcher must be self-contained, because Workbox copies
 * its source text into the generated service worker.
 */
export const apiRuntimeCaching: RuntimeCaching[] = [
  {
    urlPattern: ({ url }) => /^\/api\/songs(?:\/|$)/.test(url.pathname),
    handler: 'NetworkFirst',
    options: {
      cacheName: 'songbook-api-songs',
      expiration: { maxEntries: 200, maxAgeSeconds: 7 * 24 * 60 * 60 },
      networkTimeoutSeconds: 3,
    },
  },
  {
    urlPattern: ({ url }) => /^\/api\/songbooks(?:\/|$)/.test(url.pathname),
    handler: 'NetworkFirst',
    options: {
      cacheName: 'songbook-api-songbooks',
      expiration: { maxEntries: 50, maxAgeSeconds: 7 * 24 * 60 * 60 },
      networkTimeoutSeconds: 3,
    },
  },
  {
    urlPattern: ({ url }) => /^\/api\/artists(?:\/|$)/.test(url.pathname),
    handler: 'NetworkFirst',
    options: {
      cacheName: 'songbook-api-artists',
      expiration: { maxEntries: 50, maxAgeSeconds: 7 * 24 * 60 * 60 },
      networkTimeoutSeconds: 3,
    },
  },
  {
    urlPattern: ({ url }) => url.pathname.startsWith('/api/export/'),
    handler: 'NetworkFirst',
    options: {
      cacheName: 'songbook-api-export',
      expiration: { maxEntries: 50, maxAgeSeconds: 24 * 60 * 60 },
      networkTimeoutSeconds: 5,
    },
  },
]
