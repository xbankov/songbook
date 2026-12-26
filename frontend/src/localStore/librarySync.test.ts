import { IDBFactory } from 'fake-indexeddb'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { SyncPage } from '../api/sync'
import { openIndexedDbStore } from './indexedDbStore'
import { type LibrarySyncOptions, NotOnDeviceError, createLibrarySync } from './librarySync'
import type { LocalStore } from './localStore'
import type { PullPage } from './syncLibrary'
import { settings, song } from './testData'

const SERVER = 'https://songs.example.com'

let store: LocalStore
let server: string
let online: boolean

function page(...ids: string[]): SyncPage {
  return {
    cursor: `after-${ids.join('-')}`,
    has_more: false,
    changes: ids.map((id, index) => ({
      type: 'song',
      id,
      op: 'upsert',
      seq: index + 1,
      data: song(id),
    })),
  }
}

function sync(pull: PullPage, overrides: Partial<LibrarySyncOptions> = {}) {
  return createLibrarySync({
    openStore: async () => store,
    pull,
    server: () => server,
    isOnline: () => online,
    ...overrides,
  })
}

beforeEach(async () => {
  store = await openIndexedDbStore('test-library', new IDBFactory())
  server = SERVER
  online = true
  vi.spyOn(console, 'error').mockImplementation(() => undefined)
})

afterEach(() => {
  store.close()
  vi.restoreAllMocks()
})

describe('librarySync', () => {
  it('downloads the library and records its server', async () => {
    const library = sync(vi.fn<PullPage>().mockResolvedValue(page('a', 'b')))

    expect(await library.refresh()).toEqual({ changes: 2, removed: 0 })

    expect((await store.listSongs()).map((s) => s.id).sort()).toEqual(['a', 'b'])
    expect(await store.getServer()).toBe(SERVER)
    expect(library.state).toEqual({ syncing: false, error: null })
  })

  it('goes on from the stored cursor on the next run', async () => {
    const pull = vi.fn<PullPage>().mockResolvedValueOnce(page('a')).mockResolvedValueOnce(page())
    const library = sync(pull)

    await library.refresh()
    await library.refresh()

    expect(pull).toHaveBeenNthCalledWith(1, null)
    expect(pull).toHaveBeenNthCalledWith(2, 'after-a')
  })

  it('shares a run that is already going on', async () => {
    const pull = vi.fn<PullPage>().mockResolvedValue(page('a'))
    const library = sync(pull)

    const [first, second] = await Promise.all([library.refresh(), library.refresh()])

    expect(pull).toHaveBeenCalledTimes(1)
    expect(second).toEqual(first)
  })

  it('does not try while the device is offline', async () => {
    online = false
    const pull = vi.fn<PullPage>()

    expect(await sync(pull).refresh()).toBeNull()
    expect(pull).not.toHaveBeenCalled()
  })

  it('replaces a copy that came from another server', async () => {
    server = 'https://old.example.com'
    const library = sync(
      vi.fn<PullPage>().mockResolvedValueOnce(page('old')).mockResolvedValueOnce(page('new')),
    )
    await library.refresh()
    await library.saveSettings(settings())

    server = SERVER
    await library.refresh()

    expect(await store.listSongs()).toEqual([song('new')])
    expect(await store.getSettings()).toBeNull()
    expect(await store.getServer()).toBe(SERVER)
  })

  it('reports a failed download and keeps what was stored', async () => {
    const pull = vi
      .fn<PullPage>()
      .mockResolvedValueOnce(page('a'))
      .mockRejectedValueOnce(new Error('Server unavailable'))
      .mockResolvedValueOnce(page())
    const library = sync(pull)
    await library.refresh()

    expect(await library.refresh()).toBeNull()

    expect(library.state.error).toBe(
      'Updating the offline copy of your library failed: Server unavailable',
    )
    expect(console.error).toHaveBeenCalled()
    expect(await store.listSongs()).toEqual([song('a')])
    expect(library.state.syncing).toBe(false)

    await library.refresh()
    expect(library.state.error).toBeNull()
  })

  it('reports a store that cannot be opened and opens it again next time', async () => {
    const openStore = vi
      .fn<() => Promise<LocalStore>>()
      .mockRejectedValueOnce(new Error('IndexedDB is not available'))
      .mockResolvedValueOnce(store)
    const library = sync(vi.fn<PullPage>().mockResolvedValue(page('a')), { openStore })

    expect(await library.refresh()).toBeNull()
    expect(library.state.error).toContain('IndexedDB is not available')

    expect(await library.refresh()).toEqual({ changes: 1, removed: 0 })
    expect(openStore).toHaveBeenCalledTimes(2)
  })

  it('keeps a download error when saving the settings works', async () => {
    const library = sync(vi.fn<PullPage>().mockRejectedValue(new Error('Server unavailable')))
    await library.refresh()

    await library.saveSettings(settings())

    expect(library.state.error).toContain('Server unavailable')
    expect(await store.getSettings()).toEqual(settings())
  })

  it('removes the copy on clear', async () => {
    const library = sync(vi.fn<PullPage>().mockResolvedValue(page('a')))
    await library.refresh()
    await library.saveSettings(settings())

    await library.clear()

    expect(await store.listSongs()).toEqual([])
    expect(await store.getSettings()).toBeNull()
    expect(await store.getCursor()).toBeNull()
    expect(await store.getServer()).toBeNull()
  })

  it('does not download again when cleared while a run waits to start', async () => {
    let release: () => void = () => undefined
    const opened = new Promise<LocalStore>((resolve) => {
      release = () => {
        resolve(store)
      }
    })
    const pull = vi.fn<PullPage>().mockResolvedValue(page('a'))
    const library = sync(pull, { openStore: () => opened })

    const refreshed = library.refresh()
    const cleared = library.clear()
    release()

    expect(await refreshed).toBeNull()
    await cleared
    expect(pull).not.toHaveBeenCalled()
    expect(await store.listSongs()).toEqual([])
  })

  it('stops a running multi-page download when cleared', async () => {
    let answer: (result: SyncPage) => void = () => undefined
    const firstPage = new Promise<SyncPage>((resolve) => {
      answer = resolve
    })
    const pull = vi.fn<PullPage>().mockReturnValueOnce(firstPage).mockResolvedValue(page('b'))
    const library = sync(pull)

    const refreshed = library.refresh()
    await vi.waitFor(() => {
      expect(pull).toHaveBeenCalledTimes(1)
    })
    const cleared = library.clear()
    answer({ ...page('a'), has_more: true })

    expect(await refreshed).toBeNull()
    await cleared
    expect(pull).toHaveBeenCalledTimes(1)
    expect(await store.listSongs()).toEqual([])
    expect(await store.getCursor()).toBeNull()
    expect(library.state.error).toBeNull()
  })

  it('drops an earlier error once the copy is removed', async () => {
    const library = sync(vi.fn<PullPage>().mockRejectedValue(new Error('Server unavailable')))
    await library.refresh()
    expect(library.state.error).toContain('Server unavailable')

    await library.clear()

    expect(library.state.error).toBeNull()
  })

  it('keeps reporting a copy that could not be removed', async () => {
    const library = sync(vi.fn<PullPage>(), {
      openStore: () => Promise.reject(new Error('Storage blocked')),
    })

    await library.clear()

    expect(library.state.error).toBe(
      'Removing the offline copy of your library failed: Storage blocked',
    )
  })
})

describe('librarySync.read', () => {
  const MISSING = 'Not saved on this device'

  async function downloaded() {
    const library = sync(vi.fn<PullPage>().mockResolvedValue(page('a')))
    await library.refresh()
    return library
  }

  beforeEach(() => {
    vi.spyOn(console, 'warn').mockImplementation(() => undefined)
  })

  it('reads from the server while online', async () => {
    const library = await downloaded()

    const read = await library.read(
      async () => song('server'),
      (local) => local.getSong('a'),
      MISSING,
    )

    expect(read).toEqual({ value: song('server'), fromDevice: false })
  })

  it('reads the device copy while offline, without asking the server', async () => {
    const library = await downloaded()
    online = false
    const fromServer = vi.fn()

    const read = await library.read(fromServer, (local) => local.getSong('a'), MISSING)

    expect(read).toEqual({ value: song('a'), fromDevice: true })
    expect(fromServer).not.toHaveBeenCalled()
  })

  it('says what is missing when the device copy does not hold it', async () => {
    const library = await downloaded()
    online = false

    await expect(
      library.read(vi.fn(), (local) => local.getSong('unknown'), MISSING),
    ).rejects.toEqual(new NotOnDeviceError(MISSING))
  })

  it('reads the device copy when the server cannot be reached', async () => {
    const library = await downloaded()

    const read = await library.read(
      () => Promise.reject(new TypeError('Failed to fetch')),
      (local) => local.getSong('a'),
      MISSING,
    )

    expect(read).toEqual({ value: song('a'), fromDevice: true })
  })

  it('keeps the network error when the device copy does not hold the value', async () => {
    const library = await downloaded()
    const failure = new TypeError('Failed to fetch')

    await expect(
      library.read(
        () => Promise.reject(failure),
        (local) => local.getSong('unknown'),
        MISSING,
      ),
    ).rejects.toBe(failure)
  })

  it('keeps the network error when the device copy cannot be read', async () => {
    const library = sync(vi.fn<PullPage>(), {
      openStore: () => Promise.reject(new Error('IndexedDB is not available')),
    })
    const failure = new TypeError('Failed to fetch')

    await expect(
      library.read(
        () => Promise.reject(failure),
        (local) => local.getSong('a'),
        MISSING,
      ),
    ).rejects.toBe(failure)
    expect(console.error).toHaveBeenCalledWith(
      'The copy on this device could not be read',
      new Error('IndexedDB is not available'),
    )
  })

  it('passes on an answer from the server, such as a 404', async () => {
    const library = await downloaded()
    const notFound = new Error('Song not found')

    await expect(
      library.read(
        () => Promise.reject(notFound),
        (local) => local.getSong('a'),
        MISSING,
      ),
    ).rejects.toBe(notFound)
  })

  it('does not show a copy downloaded from another server', async () => {
    const library = await downloaded()
    server = 'https://other.example.com'
    online = false

    await expect(library.read(vi.fn(), (local) => local.getSong('a'), MISSING)).rejects.toEqual(
      new NotOnDeviceError(MISSING),
    )
  })
})
