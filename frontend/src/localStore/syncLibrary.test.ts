import { IDBFactory } from 'fake-indexeddb'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../api/client'
import type { SyncPage } from '../api/sync'
import type { LocalStore } from './localStore'
import { openIndexedDbStore } from './indexedDbStore'
import { type PullPage, syncLibrary } from './syncLibrary'
import { song, songbook } from './testData'

let store: LocalStore

function pages(...responses: (SyncPage | Error)[]) {
  const pull = vi.fn<PullPage>()
  for (const response of responses) {
    if (response instanceof Error) pull.mockRejectedValueOnce(response)
    else pull.mockResolvedValueOnce(response)
  }
  return pull
}

const cursorReset = () => new ApiError('Cursor is no longer valid.', 410, 'cursor_reset')

beforeEach(async () => {
  store = await openIndexedDbStore('test-library', new IDBFactory())
})

afterEach(() => {
  store.close()
})

describe('syncLibrary', () => {
  it('downloads the whole library page by page on the first run', async () => {
    const pull = pages(
      {
        cursor: 'c1',
        has_more: true,
        changes: [{ type: 'song', id: 'a', op: 'upsert', seq: 1, data: song('a') }],
      },
      {
        cursor: 'c2',
        has_more: false,
        changes: [{ type: 'songbook', id: 'b', op: 'upsert', seq: 2, data: songbook('b', ['a']) }],
      },
    )

    expect(await syncLibrary(store, pull)).toEqual({ changes: 2, removed: 0 })

    expect(pull.mock.calls).toEqual([[null], ['c1']])
    expect(await store.getSong('a')).toEqual(song('a'))
    expect(await store.getSongbook('b')).toEqual(songbook('b', ['a']))
    expect(await store.getCursor()).toBe('c2')
  })

  it('pulls only what changed after the stored cursor', async () => {
    await store.applyChanges(
      [{ type: 'song', id: 'a', op: 'upsert', seq: 1, data: song('a') }],
      'c1',
    )
    const pull = pages({ cursor: 'c1', has_more: false, changes: [] })

    expect(await syncLibrary(store, pull)).toEqual({ changes: 0, removed: 0 })

    expect(pull).toHaveBeenCalledWith('c1')
    expect(await store.listSongs()).toEqual([song('a')])
  })

  it('syncs from the start after a cursor reset and drops records the server lost', async () => {
    await store.applyChanges(
      [
        { type: 'song', id: 'a', op: 'upsert', seq: 1, data: song('a') },
        { type: 'song', id: 'after-backup', op: 'upsert', seq: 2, data: song('after-backup') },
      ],
      'old',
    )
    const pull = pages(cursorReset(), {
      cursor: 'new',
      has_more: false,
      changes: [{ type: 'song', id: 'a', op: 'upsert', seq: 1, data: song('a') }],
    })

    expect(await syncLibrary(store, pull)).toEqual({ changes: 1, removed: 1 })

    expect(pull.mock.calls).toEqual([['old'], [null]])
    expect(await store.listSongs()).toEqual([song('a')])
    expect(await store.getCursor()).toBe('new')
  })

  it('removes lost records on a later run when a resync was interrupted', async () => {
    await store.applyChanges(
      [{ type: 'song', id: 'lost', op: 'upsert', seq: 1, data: song('lost') }],
      'old',
    )
    const offline = new TypeError('Failed to fetch')

    await expect(syncLibrary(store, pages(cursorReset(), offline))).rejects.toBe(offline)
    expect(await store.listSongs()).toEqual([song('lost')])

    const result = await syncLibrary(store, pages({ cursor: 'new', has_more: false, changes: [] }))

    expect(result).toEqual({ changes: 0, removed: 1 })
    expect(await store.listSongs()).toEqual([])
  })

  it('gives up when the server resets the cursor twice in one run', async () => {
    const pull = pages(cursorReset(), cursorReset())

    await expect(syncLibrary(store, pull)).rejects.toThrow('Cursor is no longer valid.')
    expect(pull).toHaveBeenCalledTimes(2)
  })

  it('keeps the pages stored before a failure and goes on from there', async () => {
    const pull = pages(
      {
        cursor: 'c1',
        has_more: true,
        changes: [{ type: 'song', id: 'a', op: 'upsert', seq: 1, data: song('a') }],
      },
      new ApiError('Server error', 500),
    )

    await expect(syncLibrary(store, pull)).rejects.toThrow('Server error')

    expect(await store.listSongs()).toEqual([song('a')])
    expect(await store.getCursor()).toBe('c1')
  })

  it('stops on an empty page that claims more changes follow', async () => {
    const pull = pages({ cursor: 'c0', has_more: true, changes: [] })

    await expect(syncLibrary(store, pull)).rejects.toThrow(/empty page/)
    expect(pull).toHaveBeenCalledTimes(1)
  })

  it('runs one sync at a time when the browser has the Web Locks API', async () => {
    const request = vi.fn((_name: string, callback: () => Promise<unknown>) => callback())
    vi.stubGlobal('navigator', { locks: { request } })
    try {
      await syncLibrary(store, pages({ cursor: 'c1', has_more: false, changes: [] }))
    } finally {
      vi.unstubAllGlobals()
    }

    expect(request).toHaveBeenCalledWith('songbook-library-sync', expect.any(Function))
  })
})
