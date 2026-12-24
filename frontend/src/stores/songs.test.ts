import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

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
})
