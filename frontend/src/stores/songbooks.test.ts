import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { LocalStore } from '../localStore/localStore'
import { song, songbook } from '../localStore/testData'
import { useSongbookStore } from './songbooks'

const api = vi.hoisted(() => ({
  listSongbooks: vi.fn(),
  getSongbook: vi.fn(),
  reorderSongbook: vi.fn(),
}))
const library = vi.hoisted(() => ({ read: vi.fn() }))

vi.mock('../api/songbooks', () => api)
vi.mock('../localStore/librarySync', () => ({ librarySync: library }))

type DeviceRead = (local: LocalStore) => Promise<unknown>

function lastDeviceRead(): DeviceRead {
  return library.read.mock.lastCall?.[1] as DeviceRead
}

beforeEach(() => {
  vi.clearAllMocks()
  setActivePinia(createPinia())
})

describe('songbook store', () => {
  it('marks a songbook list read from the device copy', async () => {
    library.read.mockResolvedValue({ value: [songbook('a')], fromDevice: true })
    const store = useSongbookStore()

    await store.fetchSongbooks()

    expect(store.songbooks).toEqual([songbook('a')])
    expect(store.songbooksFromDevice).toBe(true)
  })

  it('lists the device copy latest change first', async () => {
    library.read.mockResolvedValue({ value: [], fromDevice: false })
    const store = useSongbookStore()
    await store.fetchSongbooks()
    const local = {
      getCursor: vi.fn().mockResolvedValue('5'),
      listSongbooks: vi
        .fn()
        .mockResolvedValue([songbook('old'), { ...songbook('new'), updated_at: '2026-02-01' }]),
    } as unknown as LocalStore

    const books = (await lastDeviceRead()(local)) as { id: string }[]

    expect(books.map((book) => book.id)).toEqual(['new', 'old'])
  })

  it('has no songbook list before the first page of the download', async () => {
    library.read.mockResolvedValue({ value: [], fromDevice: false })
    const store = useSongbookStore()
    await store.fetchSongbooks()
    const local = {
      getCursor: vi.fn().mockResolvedValue(null),
      listSongbooks: vi.fn().mockResolvedValue([songbook('a')]),
    } as unknown as LocalStore

    expect(await lastDeviceRead()(local)).toBeNull()
  })

  it('empties the songbook list when it fails to load', async () => {
    library.read.mockResolvedValueOnce({ value: [songbook('a')], fromDevice: true })
    library.read.mockRejectedValueOnce(
      new Error('Your songbooks are not saved on this device yet.'),
    )
    const store = useSongbookStore()
    await store.fetchSongbooks()

    await expect(store.fetchSongbooks()).rejects.toThrow('not saved on this device')

    expect(store.songbooks).toEqual([])
    expect(store.songbooksFromDevice).toBe(false)
    expect(store.loading).toBe(false)
  })

  it('builds a songbook page from the device copy', async () => {
    library.read.mockResolvedValue({ value: null, fromDevice: false })
    const store = useSongbookStore()
    await store.fetchSongbook('book')
    const local = {
      getSongbook: vi.fn().mockResolvedValue(songbook('book', ['x'])),
      getSong: vi.fn().mockResolvedValue(song('x')),
    } as unknown as LocalStore

    const detail = (await lastDeviceRead()(local)) as { entries: { song: unknown }[] }

    expect(local.getSongbook).toHaveBeenCalledWith('book')
    expect(detail.entries.map((entry) => entry.song)).toEqual([song('x')])
  })

  it('has no songbook page when the copy does not hold the songbook', async () => {
    library.read.mockResolvedValue({ value: null, fromDevice: false })
    const store = useSongbookStore()
    await store.fetchSongbook('book')
    const local = { getSongbook: vi.fn().mockResolvedValue(null) } as unknown as LocalStore

    expect(await lastDeviceRead()(local)).toBeNull()
  })

  it('marks a songbook read from the device copy until the server sends it whole', async () => {
    const book = { ...songbook('book'), entries: [] }
    library.read.mockResolvedValue({ value: book, fromDevice: true })
    api.reorderSongbook.mockResolvedValue(book)
    const store = useSongbookStore()

    await store.fetchSongbook('book')
    expect(store.currentFromDevice).toBe(true)

    await store.reorderEntries('book', [])
    expect(store.currentFromDevice).toBe(false)
  })

  it('does not keep the previous songbook when the next one fails to load', async () => {
    library.read.mockResolvedValueOnce({
      value: { ...songbook('a'), entries: [] },
      fromDevice: true,
    })
    library.read.mockRejectedValueOnce(new Error('This songbook is not saved on this device yet.'))
    const store = useSongbookStore()
    await store.fetchSongbook('a')

    await expect(store.fetchSongbook('b')).rejects.toThrow('not saved on this device')

    expect(store.current).toBeNull()
    expect(store.currentFromDevice).toBe(false)
    expect(store.loading).toBe(false)
  })
})
