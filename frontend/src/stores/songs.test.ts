import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { LocalStore } from '../localStore/localStore'
import { song } from '../localStore/testData'
import { useSongStore } from './songs'

const api = vi.hoisted(() => ({ getSong: vi.fn(), updateSong: vi.fn() }))
const library = vi.hoisted(() => ({ read: vi.fn() }))

vi.mock('../api/songs', () => api)
vi.mock('../localStore/librarySync', () => ({ librarySync: library }))

beforeEach(() => {
  vi.clearAllMocks()
  setActivePinia(createPinia())
})

describe('song store', () => {
  it('marks a song read from the device copy', async () => {
    library.read.mockResolvedValue({ value: song('a'), fromDevice: true })
    const store = useSongStore()

    await store.fetchSong('a')

    expect(store.current).toEqual(song('a'))
    expect(store.currentFromDevice).toBe(true)
  })

  it('stops showing the device copy once the server answers', async () => {
    library.read.mockResolvedValue({ value: song('a'), fromDevice: true })
    api.updateSong.mockResolvedValue({ ...song('a'), title: 'Saved' })
    const store = useSongStore()
    await store.fetchSong('a')

    await store.updateSong('a', { title: 'Saved' })

    expect(store.currentFromDevice).toBe(false)
  })

  it('does not keep the previous song when the next one fails to load', async () => {
    library.read.mockResolvedValueOnce({ value: song('a'), fromDevice: false })
    library.read.mockRejectedValueOnce(new Error('This song is not saved on this device yet.'))
    const store = useSongStore()
    await store.fetchSong('a')

    await store.fetchSong('b')

    expect(store.current).toBeNull()
    expect(store.currentFromDevice).toBe(false)
    expect(store.error).toBe('This song is not saved on this device yet.')
  })

  it('marks a song list read from the device copy', async () => {
    library.read.mockResolvedValue({ value: { items: [song('a')], total: 1 }, fromDevice: true })
    const store = useSongStore()

    await store.fetchSongs()

    expect(store.songs).toEqual([song('a')])
    expect(store.total).toBe(1)
    expect(store.songsFromDevice).toBe(true)
  })

  it('filters and pages the device copy like the server', async () => {
    library.read.mockResolvedValue({ value: { items: [], total: 0 }, fromDevice: false })
    const store = useSongStore()
    await store.fetchSongs({ search: 'two', limit: 1 })
    const fromDevice = library.read.mock.lastCall?.[1] as (local: LocalStore) => Promise<unknown>
    const local = {
      getCursor: vi.fn().mockResolvedValue('5'),
      listSongs: vi.fn().mockResolvedValue([song('1', 'One'), song('2', 'Two'), song('3', 'Two')]),
    } as unknown as LocalStore

    const result = (await fromDevice(local)) as { items: { id: string }[]; total: number }

    expect(result.items.map((item) => item.id)).toEqual(['3'])
    expect(result.total).toBe(2)
  })

  it('has no device list before the first download stored a page', async () => {
    library.read.mockResolvedValue({ value: { items: [], total: 0 }, fromDevice: false })
    const store = useSongStore()
    await store.fetchSongs()
    const fromDevice = library.read.mock.lastCall?.[1] as (local: LocalStore) => Promise<unknown>
    const local = {
      getCursor: vi.fn().mockResolvedValue(null),
      listSongs: vi.fn().mockResolvedValue([song('a')]),
    } as unknown as LocalStore

    expect(await fromDevice(local)).toBeNull()
  })

  it('empties the list when it fails to load', async () => {
    library.read.mockResolvedValueOnce({
      value: { items: [song('a')], total: 1 },
      fromDevice: true,
    })
    library.read.mockRejectedValueOnce(new Error('Your library is not saved on this device yet.'))
    const store = useSongStore()
    await store.fetchSongs()

    await store.fetchSongs({ search: 'b' })

    expect(store.songs).toEqual([])
    expect(store.total).toBe(0)
    expect(store.songsFromDevice).toBe(false)
    expect(store.error).toBe('Your library is not saved on this device yet.')
  })
})
