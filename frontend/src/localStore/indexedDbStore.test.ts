import { IDBFactory } from 'fake-indexeddb'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'

import type { LocalStore } from './localStore'
import { openIndexedDbStore } from './indexedDbStore'
import { settings, song, songbook } from './testData'

let factory: IDBFactory
let store: LocalStore

beforeEach(async () => {
  factory = new IDBFactory()
  store = await openIndexedDbStore('test-library', factory)
})

afterEach(() => {
  store.close()
})

describe('IndexedDB local store', () => {
  it('starts empty, without a cursor', async () => {
    expect(await store.listSongs()).toEqual([])
    expect(await store.listSongbooks()).toEqual([])
    expect(await store.getSong('a')).toBeNull()
    expect(await store.getSongbook('b')).toBeNull()
    expect(await store.getCursor()).toBeNull()
  })

  it('stores upserts with their cursor and keeps them after reopening', async () => {
    await store.applyChanges(
      [
        { type: 'song', id: 'a', op: 'upsert', seq: 1, data: song('a', 'Žluťoučký kůň') },
        { type: 'songbook', id: 'b', op: 'upsert', seq: 2, data: songbook('b', ['a']) },
      ],
      'cursor-2',
    )
    store.close()
    store = await openIndexedDbStore('test-library', factory)

    expect(await store.getSong('a')).toEqual(song('a', 'Žluťoučký kůň'))
    expect(await store.getSongbook('b')).toEqual(songbook('b', ['a']))
    expect(await store.listSongs()).toHaveLength(1)
    expect(await store.getCursor()).toBe('cursor-2')
  })

  it('replaces a record on upsert and removes it on delete', async () => {
    await store.applyChanges(
      [
        { type: 'song', id: 'a', op: 'upsert', seq: 1, data: song('a') },
        { type: 'song', id: 'c', op: 'upsert', seq: 2, data: song('c') },
      ],
      'cursor-2',
    )
    await store.applyChanges(
      [
        { type: 'song', id: 'a', op: 'upsert', seq: 3, data: song('a', 'Renamed') },
        { type: 'song', id: 'c', op: 'delete', seq: 4, deleted_at: '2026-01-02T00:00:00Z' },
        { type: 'songbook', id: 'gone', op: 'delete', seq: 5, deleted_at: '2026-01-02T00:00:00Z' },
      ],
      'cursor-5',
    )

    expect(await store.listSongs()).toEqual([song('a', 'Renamed')])
    expect(await store.getCursor()).toBe('cursor-5')
  })

  it('stores nothing, not even the cursor, when a page fails to apply', async () => {
    await store.applyChanges(
      [{ type: 'song', id: 'a', op: 'upsert', seq: 1, data: song('a') }],
      'cursor-1',
    )
    const broken = { ...song('x'), id: undefined } as unknown as ReturnType<typeof song>

    await expect(
      store.applyChanges(
        [
          { type: 'song', id: 'b', op: 'upsert', seq: 2, data: song('b') },
          { type: 'song', id: 'x', op: 'upsert', seq: 3, data: broken },
        ],
        'cursor-3',
      ),
    ).rejects.toThrow()

    expect(await store.listSongs()).toEqual([song('a')])
    expect(await store.getCursor()).toBe('cursor-1')
  })

  it('keeps records readable during a resync and drops the ones not sent again', async () => {
    await store.applyChanges(
      [
        { type: 'song', id: 'kept', op: 'upsert', seq: 1, data: song('kept') },
        { type: 'song', id: 'lost', op: 'upsert', seq: 2, data: song('lost') },
        { type: 'songbook', id: 'book', op: 'upsert', seq: 3, data: songbook('book') },
      ],
      'old-epoch',
    )

    await store.startResync()
    expect(await store.getCursor()).toBeNull()
    expect(await store.listSongs()).toHaveLength(2)

    await store.applyChanges(
      [{ type: 'song', id: 'kept', op: 'upsert', seq: 1, data: song('kept') }],
      'new-epoch',
    )
    expect(await store.dropUnconfirmed()).toBe(2)

    expect(await store.listSongs()).toEqual([song('kept')])
    expect(await store.listSongbooks()).toEqual([])
    expect(await store.dropUnconfirmed()).toBe(0)
  })

  it('keeps the settings and the server across reopening', async () => {
    expect(await store.getSettings()).toBeNull()
    expect(await store.getServer()).toBeNull()

    await store.reset('https://songs.example.com')
    await store.saveSettings(settings())
    store.close()
    store = await openIndexedDbStore('test-library', factory)

    expect(await store.getSettings()).toEqual(settings())
    expect(await store.getServer()).toBe('https://songs.example.com')
  })

  it('removes everything on reset and records the new server', async () => {
    await store.reset('https://old.example.com')
    await store.applyChanges(
      [
        { type: 'song', id: 'a', op: 'upsert', seq: 1, data: song('a') },
        { type: 'songbook', id: 'b', op: 'upsert', seq: 2, data: songbook('b', ['a']) },
      ],
      'cursor-2',
    )
    await store.saveSettings(settings())
    await store.startResync()

    await store.reset('https://new.example.com')

    expect(await store.listSongs()).toEqual([])
    expect(await store.listSongbooks()).toEqual([])
    expect(await store.getCursor()).toBeNull()
    expect(await store.getSettings()).toBeNull()
    expect(await store.dropUnconfirmed()).toBe(0)
    expect(await store.getServer()).toBe('https://new.example.com')
  })

  it('belongs to no server after a reset to null', async () => {
    await store.reset('https://songs.example.com')
    await store.reset(null)
    expect(await store.getServer()).toBeNull()
  })
})
