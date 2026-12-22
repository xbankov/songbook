import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import {
  CHECK_INTERVAL_MS,
  checkForUpdate,
  checkForUpdateNow,
  isNewer,
  parseRelease,
  parseVersion,
  type InstalledVersion,
} from './updates'

const download = 'https://github.com/xbankov/songbook/releases/download/v2.1.0'

function release(overrides: Record<string, unknown> = {}) {
  return {
    tag_name: 'v2.1.0',
    html_url: 'https://github.com/xbankov/songbook/releases/tag/v2.1.0',
    assets: [
      {
        name: 'songbook-v2.1.0.apk',
        size: 12_345_678,
        browser_download_url: `${download}/songbook-v2.1.0.apk`,
      },
      {
        name: 'songbook-v2.1.0.apk.sha256',
        size: 85,
        browser_download_url: `${download}/songbook-v2.1.0.apk.sha256`,
      },
    ],
    ...overrides,
  }
}

const expectedUpdate = {
  version: '2.1.0',
  releaseUrl: 'https://github.com/xbankov/songbook/releases/tag/v2.1.0',
  apkUrl: `${download}/songbook-v2.1.0.apk`,
  apkSize: 12_345_678,
  checksumUrl: `${download}/songbook-v2.1.0.apk.sha256`,
}

function installed(versionName: string): () => Promise<InstalledVersion> {
  return async () => ({ versionName, versionCode: 7 })
}

describe('parseVersion', () => {
  it.each([
    ['v2.1.0', [2, 1, 0]],
    ['2.1', [2, 1]],
    [' 10.0.3 ', [10, 0, 3]],
  ])('reads %j', (text, expected) => {
    expect(parseVersion(text)).toEqual(expected)
  })

  it.each(['', 'v', '2.1.0-beta', '0.0.0-ci', 'latest', '2..1'])('rejects %j', (text) => {
    expect(parseVersion(text)).toBeNull()
  })
})

describe('isNewer', () => {
  it.each([
    [[2, 1, 0], [2, 0, 9], true],
    [[2, 10], [2, 9, 9], true],
    [[3], [2, 99], true],
    [[2, 1, 0], [2, 1], false],
    [[2, 1], [2, 1, 0], false],
    [[2, 0, 9], [2, 1, 0], false],
  ])('%j over %j is %s', (candidate, current, expected) => {
    expect(isNewer(candidate, current)).toBe(expected)
  })
})

describe('parseRelease', () => {
  beforeEach(() => {
    vi.spyOn(console, 'warn').mockImplementation(() => {})
  })
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('reads the APK and its checksum', () => {
    expect(parseRelease(release())).toEqual(expectedUpdate)
  })

  it('skips a release without a checksum', () => {
    const body = release()
    body.assets = body.assets.slice(0, 1)
    expect(parseRelease(body)).toBeNull()
  })

  it('skips a release without an APK', () => {
    expect(parseRelease(release({ assets: [] }))).toBeNull()
  })

  it('ignores assets hosted outside the repository', () => {
    const body = release()
    body.assets[0].browser_download_url = 'https://evil.example.com/songbook-v2.1.0.apk'
    expect(parseRelease(body)).toBeNull()
  })

  it('ignores an APK of a different version', () => {
    const body = release({ tag_name: 'v2.2.0' })
    expect(parseRelease(body)).toBeNull()
  })

  it.each([null, {}, { tag_name: 'nightly' }, { tag_name: 3 }])('skips %j', (body) => {
    expect(parseRelease(body)).toBeNull()
  })

  it('falls back to the tag page for an unexpected release link', () => {
    const update = parseRelease(release({ html_url: 'https://evil.example.com/' }))
    expect(update?.releaseUrl).toBe('https://github.com/xbankov/songbook/releases/tag/v2.1.0')
  })
})

describe('checkForUpdate', () => {
  const now = 1_800_000_000_000
  let store: Map<string, string>

  beforeEach(() => {
    store = new Map()
    vi.stubGlobal('localStorage', {
      getItem: (key: string) => store.get(key) ?? null,
      setItem: (key: string, value: string) => store.set(key, value),
    })
    vi.spyOn(console, 'warn').mockImplementation(() => {})
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('offers a newer release', async () => {
    const fetchImpl = vi.fn(async () => Response.json(release()))
    const update = await checkForUpdate({
      fetchImpl,
      getVersion: installed('2.0.0'),
      now,
      online: true,
    })
    expect(update).toEqual(expectedUpdate)
    expect(fetchImpl).toHaveBeenCalledWith(
      'https://api.github.com/repos/xbankov/songbook/releases/latest',
      expect.anything(),
    )
  })

  it.each(['2.1.0', '2.2'])('offers nothing when %s is installed', async (version) => {
    const fetchImpl = vi.fn(async () => Response.json(release()))
    const update = await checkForUpdate({
      fetchImpl,
      getVersion: installed(version),
      now,
      online: true,
    })
    expect(update).toBeNull()
  })

  it('uses a recent answer instead of asking GitHub again', async () => {
    const fetchImpl = vi.fn(async () => Response.json(release()))
    const options = { fetchImpl, getVersion: installed('2.0.0'), online: true }
    await checkForUpdate({ ...options, now })
    const again = await checkForUpdate({ ...options, now: now + CHECK_INTERVAL_MS - 1 })
    expect(again).toEqual(expectedUpdate)
    expect(fetchImpl).toHaveBeenCalledTimes(1)

    await checkForUpdate({ ...options, now: now + CHECK_INTERVAL_MS })
    expect(fetchImpl).toHaveBeenCalledTimes(2)
  })

  it('stops offering a cached release once it is installed', async () => {
    const fetchImpl = vi.fn(async () => Response.json(release()))
    await checkForUpdate({ fetchImpl, getVersion: installed('2.0.0'), now, online: true })
    const after = await checkForUpdate({
      fetchImpl,
      getVersion: installed('2.1.0'),
      now: now + 1,
      online: true,
    })
    expect(after).toBeNull()
  })

  it('does not ask GitHub when offline', async () => {
    const fetchImpl = vi.fn(async () => Response.json(release()))
    const update = await checkForUpdate({
      fetchImpl,
      getVersion: installed('2.0.0'),
      now,
      online: false,
    })
    expect(update).toBeNull()
    expect(fetchImpl).not.toHaveBeenCalled()
  })

  it('treats a repository without releases as up to date', async () => {
    const fetchImpl = vi.fn(async () => new Response('Not Found', { status: 404 }))
    const update = await checkForUpdate({
      fetchImpl,
      getVersion: installed('2.0.0'),
      now,
      online: true,
    })
    expect(update).toBeNull()
    expect(console.warn).not.toHaveBeenCalled()
  })

  it.each([
    ['a network error', async () => Promise.reject(new TypeError('Failed to fetch'))],
    ['a rate limit', async () => new Response('limit', { status: 403 })],
    ['a server error', async () => new Response('down', { status: 502 })],
    ['a broken body', async () => new Response('<html>', { status: 200 })],
  ])('logs and skips %s', async (_label, fetchImpl) => {
    const update = await checkForUpdate({
      fetchImpl,
      getVersion: installed('2.0.0'),
      now,
      online: true,
    })
    expect(update).toBeNull()
    expect(console.warn).toHaveBeenCalledWith('Update check failed', expect.anything())
    expect(store.size).toBe(0)
  })

  it('logs and skips when the installed version cannot be read', async () => {
    const fetchImpl = vi.fn(async () => Response.json(release()))
    const update = await checkForUpdate({
      fetchImpl,
      getVersion: () => Promise.reject(new Error('not implemented')),
      now,
      online: true,
    })
    expect(update).toBeNull()
    expect(fetchImpl).not.toHaveBeenCalled()
    expect(console.warn).toHaveBeenCalledWith('Update check failed', expect.anything())
  })

  it('does not check a development build without a release version', async () => {
    const fetchImpl = vi.fn(async () => Response.json(release()))
    const update = await checkForUpdate({
      fetchImpl,
      getVersion: installed('0.0.0-ci'),
      now,
      online: true,
    })
    expect(update).toBeNull()
    expect(fetchImpl).not.toHaveBeenCalled()
  })

  it('asks GitHub again when the cache cannot be read', async () => {
    store.set('update_check', '{not json')
    const fetchImpl = vi.fn(async () => Response.json(release()))
    const update = await checkForUpdate({
      fetchImpl,
      getVersion: installed('2.0.0'),
      now,
      online: true,
    })
    expect(update).toEqual(expectedUpdate)
    expect(fetchImpl).toHaveBeenCalledTimes(1)
  })
})

describe('checkForUpdateNow', () => {
  const now = 1_800_000_000_000
  let store: Map<string, string>

  beforeEach(() => {
    store = new Map()
    vi.stubGlobal('localStorage', {
      getItem: (key: string) => store.get(key) ?? null,
      setItem: (key: string, value: string) => store.set(key, value),
    })
    vi.spyOn(console, 'warn').mockImplementation(() => {})
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('asks GitHub even when a recent answer is cached', async () => {
    store.set('update_check', JSON.stringify({ checkedAt: now - 1, update: null }))
    const fetchImpl = vi.fn(async () => Response.json(release()))
    const options = { fetchImpl, getVersion: installed('2.0.0'), now, online: true }
    expect(await checkForUpdateNow(options)).toEqual(expectedUpdate)
    expect(fetchImpl).toHaveBeenCalledTimes(1)

    // The launch check then reuses the fresh answer.
    expect(await checkForUpdate({ ...options, now: now + 1 })).toEqual(expectedUpdate)
    expect(fetchImpl).toHaveBeenCalledTimes(1)
  })

  it.each(['2.1.0', '2.2'])('offers nothing when %s is installed', async (version) => {
    const fetchImpl = vi.fn(async () => Response.json(release()))
    expect(
      await checkForUpdateNow({ fetchImpl, getVersion: installed(version), now, online: true }),
    ).toBeNull()
  })

  it('treats a repository without releases as up to date', async () => {
    const fetchImpl = vi.fn(async () => new Response('Not Found', { status: 404 }))
    expect(
      await checkForUpdateNow({ fetchImpl, getVersion: installed('2.0.0'), now, online: true }),
    ).toBeNull()
  })

  it('says so when offline, without asking GitHub', async () => {
    const fetchImpl = vi.fn(async () => Response.json(release()))
    await expect(
      checkForUpdateNow({ fetchImpl, getVersion: installed('2.0.0'), now, online: false }),
    ).rejects.toThrow('You are offline. Connect to the internet and try again.')
    expect(fetchImpl).not.toHaveBeenCalled()
  })

  it.each([
    ['a network error', async () => Promise.reject(new TypeError('Failed to fetch'))],
    ['a rate limit', async () => new Response('limit', { status: 403 })],
    ['a broken body', async () => new Response('<html>', { status: 200 })],
  ])('reports %s and keeps the cache', async (_label, fetchImpl) => {
    await expect(
      checkForUpdateNow({ fetchImpl, getVersion: installed('2.0.0'), now, online: true }),
    ).rejects.toThrow('Could not reach GitHub to check for updates. Try again later.')
    expect(console.warn).toHaveBeenCalledWith('Update check failed', expect.anything())
    expect(store.size).toBe(0)
  })

  it('reports an installed version it cannot read', async () => {
    const fetchImpl = vi.fn(async () => Response.json(release()))
    await expect(
      checkForUpdateNow({
        fetchImpl,
        getVersion: () => Promise.reject(new Error('not implemented')),
        now,
        online: true,
      }),
    ).rejects.toThrow('Could not read the installed version of Songbook.')
    expect(fetchImpl).not.toHaveBeenCalled()
  })

  it('reports a development build that cannot be updated', async () => {
    const fetchImpl = vi.fn(async () => Response.json(release()))
    await expect(
      checkForUpdateNow({ fetchImpl, getVersion: installed('0.0.0-ci'), now, online: true }),
    ).rejects.toThrow('This build (0.0.0-ci) is not a release, so it cannot be updated.')
    expect(fetchImpl).not.toHaveBeenCalled()
  })
})
