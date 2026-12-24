import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { effectScope, nextTick, ref } from 'vue'
import * as songsApi from '../api/songs'
import { songChords, useSongDetail } from './useSongDetail'

vi.mock('../api/songs', () => ({
  getSong: vi.fn(),
  analyzeSong: vi.fn(),
  listSongSources: vi.fn(),
}))
// Set by a test to make the song come from the device's copy.
const device = vi.hoisted(() => ({ read: false }))

vi.mock('../localStore/librarySync', () => ({
  librarySync: {
    read: async (fromServer: () => Promise<unknown>) => ({
      value: await fromServer(),
      fromDevice: device.read,
    }),
  },
}))
vi.mock('../stores/settings', () => ({
  useSettingsStore: () => ({ fetchSettings: vi.fn(async () => {}) }),
}))

function song(id: string, body = '[G]Hello [C]world'): songsApi.SongResponse {
  return {
    id,
    title: `Song ${id}`,
    artist: null,
    body,
    key: null,
    capo: 0,
    version: 1,
    metadata: {},
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  } as unknown as songsApi.SongResponse
}

function analysis(key: string): songsApi.SongAnalysis {
  return { suggested_key: key } as songsApi.SongAnalysis
}

const source: songsApi.SongSource = {
  source_type: 'url',
  source_url: 'https://example.com/song',
  fetched_at: '2026-01-01T00:00:00Z',
} as songsApi.SongSource

// Lets every pending promise in the load chain settle.
async function settle() {
  for (let i = 0; i < 10; i++) await Promise.resolve()
  await nextTick()
}

function setup(id = 'a') {
  const songId = ref(id)
  const onLoaded = vi.fn()
  const scope = effectScope()
  const detail = scope.run(() => useSongDetail(() => songId.value, onLoaded))!
  return { detail, songId, onLoaded, scope }
}

beforeEach(() => {
  setActivePinia(createPinia())
  vi.mocked(songsApi.getSong).mockImplementation(async (id) => song(id))
  vi.mocked(songsApi.analyzeSong).mockImplementation(async (id) => analysis(`key-${id}`))
  vi.mocked(songsApi.listSongSources).mockResolvedValue([source])
  vi.spyOn(console, 'warn').mockImplementation(() => {})
})

afterEach(() => {
  device.read = false
  vi.resetAllMocks()
  vi.restoreAllMocks()
})

describe('songChords', () => {
  it('lists each chord once, sorted, and skips annotations', () => {
    expect(songChords('[G]a [C]b [G]c [Am7]d [N.C.]e [*Riff]f')).toEqual(['Am7', 'C', 'G'])
    expect(songChords('no chords here')).toEqual([])
  })
})

describe('useSongDetail', () => {
  it('loads the song, its analysis and its sources', async () => {
    const { detail, onLoaded } = setup('a')
    await settle()

    expect(detail.song.value?.id).toBe('a')
    expect(onLoaded).toHaveBeenCalledWith(expect.objectContaining({ id: 'a' }))
    expect(detail.analysis.value?.suggested_key).toBe('key-a')
    expect(detail.sources.value).toEqual([source])
    expect(detail.chords.value).toEqual(['C', 'G'])
  })

  it('reports a song that could not be loaded', async () => {
    vi.mocked(songsApi.getSong).mockRejectedValue(new Error('Not found'))
    const { detail, onLoaded } = setup('a')
    await settle()

    expect(onLoaded).toHaveBeenCalledWith(null)
    expect(detail.analysis.value).toBeNull()
    expect(songsApi.analyzeSong).not.toHaveBeenCalled()
  })

  it('still shows the song when analysis and sources fail', async () => {
    vi.mocked(songsApi.analyzeSong).mockRejectedValue(new Error('boom'))
    vi.mocked(songsApi.listSongSources).mockRejectedValue(new Error('boom'))
    const { detail } = setup('a')
    await settle()

    expect(detail.song.value?.id).toBe('a')
    expect(detail.analysis.value).toBeNull()
    expect(detail.sources.value).toEqual([])
    expect(console.warn).toHaveBeenCalledTimes(2)
  })

  it('skips the analysis and sources for a song read from the device', async () => {
    device.read = true
    const { detail, onLoaded } = setup('a')
    await settle()

    expect(onLoaded).toHaveBeenCalledWith(expect.objectContaining({ id: 'a' }))
    expect(songsApi.analyzeSong).not.toHaveBeenCalled()
    expect(songsApi.listSongSources).not.toHaveBeenCalled()
    expect(detail.analysis.value).toBeNull()
    expect(detail.sources.value).toEqual([])
  })

  it('ignores a slow response for a song the user already left', async () => {
    let resolveFirst: (value: songsApi.SongAnalysis) => void = () => {}
    vi.mocked(songsApi.analyzeSong).mockImplementation((id) =>
      id === 'a'
        ? new Promise((resolve) => (resolveFirst = resolve))
        : Promise.resolve(analysis(`key-${id}`)),
    )
    const { detail, songId } = setup('a')
    await settle()

    songId.value = 'b'
    await settle()
    resolveFirst(analysis('key-a'))
    await settle()

    expect(detail.song.value?.id).toBe('b')
    expect(detail.analysis.value?.suggested_key).toBe('key-b')
  })

  it('refreshes the analysis and keeps the old one when that fails', async () => {
    const { detail } = setup('a')
    await settle()

    vi.mocked(songsApi.analyzeSong).mockResolvedValueOnce(analysis('new'))
    await detail.refreshAnalysis()
    expect(detail.analysis.value?.suggested_key).toBe('new')

    vi.mocked(songsApi.analyzeSong).mockRejectedValueOnce(new Error('boom'))
    await detail.refreshAnalysis()
    expect(detail.analysis.value?.suggested_key).toBe('new')
  })
})
