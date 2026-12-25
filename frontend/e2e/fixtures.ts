import type { Page } from '@playwright/test'

export const song = {
  id: '11111111-1111-1111-1111-111111111111',
  title: 'Test Song',
  artist: 'Test Artist',
  capo: 2,
  key: 'G',
  body: ['{start_of_verse}', '[G]Hello [C]world', '{end_of_verse}'].join('\n'),
  metadata: {},
  tags: ['difficulty:easy', 'genre:bluegrass'],
  version: 1,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
}

export const version = {
  id: '33333333-3333-3333-3333-333333333333',
  song_id: song.id,
  version: 1,
  title: 'Old Title',
  artist: 'Old Artist',
  capo: 0,
  key: null,
  body: '{start_of_verse}\n[G]Old line\n{end_of_verse}',
  author: 'Test User',
  created_at: '2025-12-01T00:00:00Z',
}

export const song2 = {
  ...song,
  id: '55555555-5555-5555-5555-555555555555',
  title: 'Second Song',
}

export const songbook = {
  id: '66666666-6666-6666-6666-666666666666',
  name: 'My Book',
  subtitle: null as string | null,
  description: 'A test songbook',
  author: 'Jane',
  date: null as string | null,
  genre: null as string | null,
  difficulty: null as string | null,
  print_settings: {} as Record<string, unknown>,
  has_cover_image: false,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
  entries: [
    {
      id: '77777777-7777-7777-7777-777777777777',
      song_id: song.id,
      songbook_id: '66666666-6666-6666-6666-666666666666',
      sort_order: 0,
      transpose: 0,
      double_column: 0,
      capo: null as number | null,
      song,
    },
    {
      id: '88888888-8888-8888-8888-888888888888',
      song_id: song2.id,
      songbook_id: '66666666-6666-6666-6666-666666666666',
      sort_order: 1,
      transpose: 0,
      double_column: 0,
      capo: null as number | null,
      song: song2,
    },
  ],
}

export const settings = {
  id: '22222222-2222-2222-2222-222222222222',
  transpose: 0,
  double_column: false,
  font: 'DejaVu Sans Mono',
  font_size: 9,
  display_mode: 'above',
  find_spotify_links: true,
}

/** The whole mocked library as one page of the sync feed. */
export function syncPage() {
  const { entries, ...book } = songbook
  return {
    cursor: 'e2e-cursor',
    has_more: false,
    changes: [
      { type: 'song', id: song.id, op: 'upsert', seq: 1, data: song },
      { type: 'song', id: song2.id, op: 'upsert', seq: 2, data: song2 },
      {
        type: 'songbook',
        id: songbook.id,
        op: 'upsert',
        seq: 3,
        data: {
          ...book,
          chord_diagrams: 'none',
          entries: entries.map(({ id, song_id, transpose, double_column, capo }) => ({
            id,
            song_id,
            transpose,
            double_column,
            capo,
          })),
        },
      },
    ],
  }
}

/**
 * Mock the API so e2e tests do not need Postgres, Redis, or the FastAPI app.
 * Only paths under `/api/` are intercepted; Vite module requests continue.
 */
export async function mockApi(
  page: Page,
  {
    authenticated = true,
    unauthorized = false,
    seedAuthOnce = false,
  }: { authenticated?: boolean; unauthorized?: boolean; seedAuthOnce?: boolean } = {},
) {
  await page.addInitScript(
    ({ isAuthenticated, seedOnce }) => {
      if (!isAuthenticated) {
        localStorage.removeItem('auth')
        return
      }
      if (seedOnce && sessionStorage.getItem('e2e-auth-seeded') === '1') {
        return
      }
      localStorage.setItem('auth', JSON.stringify({ accessToken: 'e2e-token' }))
      if (seedOnce) sessionStorage.setItem('e2e-auth-seeded', '1')
    },
    { isAuthenticated: authenticated, seedOnce: seedAuthOnce },
  )

  await page.route('**/*', async (route) => {
    const url = new URL(route.request().url())
    if (!url.pathname.startsWith('/api/')) {
      return route.continue()
    }
    if (unauthorized) {
      return route.fulfill({ status: 401, json: { detail: 'Not authenticated' } })
    }
    if (url.pathname === '/api/settings') {
      return route.fulfill({ json: settings })
    }
    if (url.pathname === '/api/songs') {
      return route.fulfill({
        json: [song],
        headers: { 'X-Total-Count': '1' },
      })
    }
    if (url.pathname === `/api/songs/${song.id}`) {
      return route.fulfill({ json: song })
    }
    if (url.pathname === '/api/chords') {
      const chord = url.searchParams.get('chord') ?? ''
      const shapes: Record<string, number[]> = {
        G: [3, 2, 0, 0, 0, 3],
        C: [0, 3, 2, 0, 1, 0],
        G7: [3, 2, 0, 0, 0, 1],
      }
      return route.fulfill({ json: { name: chord, frets: shapes[chord] ?? [0, 3, 2, 0, 1, 0] } })
    }
    if (url.pathname === `/api/songs/${song.id}/analyze`) {
      return route.fulfill({
        json: {
          suggested_key: null,
          confidence: null,
          method: null,
          key_type: null,
          chord_count: 0,
          key_chords: [],
          chords: [],
        },
      })
    }
    if (url.pathname === `/api/songs/${song.id}/versions`) {
      return route.fulfill({ json: [version] })
    }
    if (/^\/api\/songs\/[^/]+\/tabs$/.test(url.pathname) && route.request().method() === 'GET') {
      return route.fulfill({ json: [] })
    }
    if (/^\/api\/songs\/[^/]+\/sources$/.test(url.pathname) && route.request().method() === 'GET') {
      return route.fulfill({ json: [] })
    }
    if (url.pathname === '/api/songbooks' && route.request().method() === 'GET') {
      const { entries, ...book } = songbook
      return route.fulfill({ json: [book] })
    }
    if (url.pathname === `/api/songbooks/${songbook.id}` && route.request().method() === 'GET') {
      return route.fulfill({ json: songbook })
    }
    if (url.pathname === `/api/songbooks/${songbook.id}` && route.request().method() === 'PUT') {
      return route.fulfill({
        json: { ...songbook, ...route.request().postDataJSON() },
      })
    }
    if (url.pathname === `/api/songbooks/${songbook.id}` && route.request().method() === 'DELETE') {
      return route.fulfill({ status: 204, body: '' })
    }
    if (
      url.pathname === `/api/songbooks/${songbook.id}/order` &&
      route.request().method() === 'PUT'
    ) {
      const body = route.request().postDataJSON() as { entry_ids: string[] }
      const entries = body.entry_ids.map((entryId, index) => {
        const entry = songbook.entries.find((item) => item.id === entryId)
        return { ...entry, sort_order: index }
      })
      return route.fulfill({ json: { ...songbook, entries } })
    }
    if (
      url.pathname.startsWith(`/api/songbooks/${songbook.id}/songs/`) &&
      route.request().method() === 'PUT'
    ) {
      const entryId = url.pathname.split('/').pop()
      const entry = songbook.entries.find((item) => item.id === entryId)
      return route.fulfill({
        json: { ...entry, ...route.request().postDataJSON() },
      })
    }
    if (url.pathname === `/api/songs/${song.id}/versions/1` && route.request().method() === 'GET') {
      return route.fulfill({ json: version })
    }
    if (
      url.pathname === `/api/songs/${song.id}/versions/1/favorite` &&
      route.request().method() === 'POST'
    ) {
      return route.fulfill({
        json: { ...song, metadata: { favorite_versions: [1] } },
      })
    }
    if (
      url.pathname === `/api/songs/${song.id}/versions/1/favorite` &&
      route.request().method() === 'DELETE'
    ) {
      return route.fulfill({
        json: { ...song, metadata: { favorite_versions: [] } },
      })
    }
    if (
      url.pathname === `/api/songs/${song.id}/versions/1/fork` &&
      route.request().method() === 'POST'
    ) {
      return route.fulfill({
        json: {
          ...song,
          id: '44444444-4444-4444-4444-444444444444',
          title: 'Old Title (fork)',
          metadata: { forked_from: song.id, forked_version: 1 },
        },
      })
    }
    if (
      url.pathname === `/api/songs/${song.id}/versions/1/restore` &&
      route.request().method() === 'POST'
    ) {
      return route.fulfill({
        json: {
          ...song,
          title: version.title,
          artist: version.artist,
          capo: version.capo,
          key: version.key,
          body: version.body,
          version: 2,
        },
      })
    }
    if (url.pathname === `/api/export/song/${song.id}/pdf`) {
      return route.fulfill({
        status: 200,
        contentType: 'application/pdf',
        body: '%PDF-1.4\n%%EOF',
      })
    }
    if (url.pathname === `/api/songs/${song.id}/export`) {
      return route.fulfill({
        status: 200,
        contentType: 'text/plain',
        body: '{title: Test Song}\n[G]Hello [C]world\n',
      })
    }
    if (url.pathname === '/api/songs/export/selected') {
      return route.fulfill({
        status: 200,
        contentType: 'text/plain',
        body: '{title: Test Song}\n[G]Hello [C]world\n',
      })
    }
    if (url.pathname === '/api/export/selected/pdf') {
      return route.fulfill({
        status: 200,
        contentType: 'application/pdf',
        body: '%PDF-1.4\n%%EOF',
      })
    }
    if (url.pathname === `/api/export/songbook/${songbook.id}/chordpro`) {
      return route.fulfill({
        status: 200,
        contentType: 'text/plain',
        body: '{title: Test Song}\n[G]Hello [C]world\n',
      })
    }
    if (url.pathname === '/api/sync/changes') {
      return route.fulfill({ json: syncPage() })
    }
    return route.fulfill({
      status: 404,
      json: { detail: `No e2e mock for ${url.pathname}` },
    })
  })
}

/**
 * How the faked Updater plugin answers `installRelease`: `confirm` reports
 * download progress and then waits, as the app does while Android's install
 * dialog is open; the others reject with the plugin's error codes.
 */
export type FakeInstall = 'confirm' | 'checksumMismatch' | 'notAllowed'

/** Calls the faked Updater plugin received, read with `updaterCalls`. */
export interface UpdaterCalls {
  installRelease: { url: string; checksumUrl: string }[]
  openInstallSettings: number
}

/**
 * Make the page look like the Capacitor app. Capacitor treats the page as
 * Android when its native bridge is present, and calls native plugins through
 * `nativePromise` and `nativeCallback`. The Updater plugin reports
 * `versionName` and answers installs as `install` says.
 */
export async function asNativeApp(
  page: Page,
  {
    serverUrl,
    versionName = '1.0.0',
    install = 'confirm',
  }: { serverUrl?: string; versionName?: string; install?: FakeInstall } = {},
) {
  await page.addInitScript(
    ({ url, name, installMode }) => {
      const win = window as unknown as Record<string, unknown>
      const calls: UpdaterCalls = { installRelease: [], openInstallSettings: 0 }
      const listeners: ((event: unknown) => void)[] = []
      const emit = (event: unknown) => listeners.forEach((listener) => listener(event))
      const pluginError = (message: string, code: string) =>
        Object.assign(new Error(message), { code })
      win.__updaterCalls = calls
      win.androidBridge = { postMessage: () => {} }
      win.Capacitor = {
        isNativePlatform: () => true,
        PluginHeaders: [
          {
            name: 'Updater',
            methods: [
              { name: 'getVersion', rtype: 'promise' },
              { name: 'installRelease', rtype: 'promise' },
              { name: 'openInstallSettings', rtype: 'promise' },
              { name: 'addListener', rtype: 'callback' },
              { name: 'removeListener', rtype: 'promise' },
            ],
          },
        ],
        nativeCallback: (
          plugin: string,
          method: string,
          _options: unknown,
          callback: (event: unknown) => void,
        ) => {
          if (plugin === 'Updater' && method === 'addListener') {
            listeners.push(callback)
            return `listener-${listeners.length}`
          }
          throw new Error(`${plugin}.${method} is not faked`)
        },
        nativePromise: async (plugin: string, method: string, options: unknown) => {
          if (plugin !== 'Updater') throw new Error(`${plugin}.${method} is not faked`)
          switch (method) {
            case 'getVersion':
              return { versionName: name, versionCode: 1 }
            case 'removeListener':
              return undefined
            case 'openInstallSettings':
              calls.openInstallSettings += 1
              return undefined
            case 'installRelease':
              calls.installRelease.push(options as UpdaterCalls['installRelease'][number])
              if (installMode === 'notAllowed') {
                throw pluginError(
                  'Android does not allow Songbook to install updates yet.',
                  'INSTALL_NOT_ALLOWED',
                )
              }
              emit({ stage: 'downloading', percent: 62 })
              if (installMode === 'checksumMismatch') {
                await new Promise((resolve) => setTimeout(resolve, 300))
                throw pluginError(
                  'The downloaded update did not match its checksum, so it was not installed. Try again later.',
                  'CHECKSUM_MISMATCH',
                )
              }
              await new Promise((resolve) => setTimeout(resolve, 300))
              emit({ stage: 'installing' })
              return new Promise(() => {})
            default:
              throw new Error(`Updater.${method} is not faked`)
          }
        },
      }
      if (url && !localStorage.getItem('server_url')) localStorage.setItem('server_url', url)
    },
    { url: serverUrl, name: versionName, installMode: install },
  )
}

/** What the faked Updater plugin has been asked to do so far. */
export async function updaterCalls(page: Page): Promise<UpdaterCalls> {
  return page.evaluate(() => (window as unknown as { __updaterCalls: UpdaterCalls }).__updaterCalls)
}

/** Answer the app's update check as GitHub does when no release exists yet. */
export async function mockNoRelease(page: Page) {
  await page.route('https://api.github.com/**', (route) =>
    route.fulfill({
      status: 404,
      headers: { 'Access-Control-Allow-Origin': '*' },
      json: { message: 'Not Found' },
    }),
  )
}
