import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import * as songsApi from '../api/songs'
import { useSongStore } from '../stores/songs'
import { confirmAction } from './useConfirmDialog'
import { useVersionHistory } from './useVersionHistory'

vi.mock('./useConfirmDialog', () => ({ confirmAction: vi.fn() }))

vi.mock('../api/songs', () => ({
  listVersions: vi.fn(),
  restoreVersion: vi.fn(),
  favoriteVersion: vi.fn(),
  unfavoriteVersion: vi.fn(),
  forkVersion: vi.fn(),
}))

function song(id: string, version = 1, favorites: number[] = []): songsApi.SongResponse {
  return {
    id,
    title: 'Song',
    body: '',
    version,
    metadata: { favorite_versions: favorites },
  } as unknown as songsApi.SongResponse
}

function version(n: number): songsApi.SongVersion {
  return { id: `v${n}`, version: n, author: 'me', created_at: '' } as songsApi.SongVersion
}

const writeText = vi.fn(async (_text: string) => {})

function setup(id = 'a') {
  const songId = ref(id)
  const onRestored = vi.fn(async () => {})
  const openForked = vi.fn()
  const history = useVersionHistory(() => songId.value, { onRestored, openForked })
  return { history, songId, onRestored, openForked }
}

beforeEach(() => {
  setActivePinia(createPinia())
  useSongStore().current = song('a', 2)
  vi.mocked(confirmAction).mockResolvedValue(true)
  vi.stubGlobal('window', { location: { origin: 'https://songs.test' } })
  vi.stubGlobal('navigator', { clipboard: { writeText } })
  vi.mocked(songsApi.listVersions).mockResolvedValue([version(2), version(1)])
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.resetAllMocks()
})

describe('useVersionHistory', () => {
  it('loads the list once and keeps it while the song stays', async () => {
    const { history } = setup()

    await history.toggle()
    expect(history.open.value).toBe(true)
    expect(history.versions.value).toHaveLength(2)
    await history.toggle()
    await history.toggle()
    expect(songsApi.listVersions).toHaveBeenCalledTimes(1)

    history.reset()
    expect(history.open.value).toBe(false)
    expect(history.versions.value).toEqual([])
  })

  it('shows why the list could not load', async () => {
    vi.mocked(songsApi.listVersions).mockRejectedValue(new Error('Server down'))
    const { history } = setup()

    await history.toggle()
    expect(history.error.value).toBe('Server down')
    expect(history.loading.value).toBe(false)
  })

  it('toggles a favourite from the current song metadata', async () => {
    const store = useSongStore()
    vi.mocked(songsApi.favoriteVersion).mockResolvedValue(song('a', 2, [1]))
    vi.mocked(songsApi.unfavoriteVersion).mockResolvedValue(song('a', 2, []))
    const { history } = setup()

    await history.toggleFavorite(version(1))
    expect(songsApi.favoriteVersion).toHaveBeenCalledWith('a', 1)
    expect(history.favorites.value).toEqual([1])
    expect(store.current?.metadata?.favorite_versions).toEqual([1])

    await history.toggleFavorite(version(1))
    expect(songsApi.unfavoriteVersion).toHaveBeenCalledWith('a', 1)
    expect(history.favorites.value).toEqual([])
  })

  it('copies a permalink and reports a refused clipboard', async () => {
    const { history } = setup()

    await history.copyLink(version(1))
    expect(writeText).toHaveBeenCalledWith('https://songs.test/songs/a/print?version=1')
    expect(history.notice.value).toBe('Link to v1 copied')

    writeText.mockRejectedValueOnce(new Error('denied'))
    await history.copyLink(version(1))
    expect(history.error.value).toBe('Could not copy the link')
  })

  it('forks a version only after confirmation', async () => {
    const forked = song('b')
    vi.mocked(songsApi.forkVersion).mockResolvedValue(forked)
    const { history, openForked } = setup()

    vi.mocked(confirmAction).mockResolvedValueOnce(false)
    await history.fork(version(1))
    expect(songsApi.forkVersion).not.toHaveBeenCalled()

    await history.fork(version(1))
    expect(openForked).toHaveBeenCalledWith(forked)
  })

  it('restores a version, refreshes the song and reloads the list', async () => {
    const store = useSongStore()
    vi.mocked(songsApi.restoreVersion).mockResolvedValue(song('a', 3))
    const { history, onRestored } = setup()

    await history.restore(version(1))
    expect(store.current?.version).toBe(3)
    expect(onRestored).toHaveBeenCalled()
    expect(songsApi.listVersions).toHaveBeenCalledWith('a')
    expect(history.restoring.value).toBeNull()
  })

  it('ignores a restore that finishes after the user left the song', async () => {
    const store = useSongStore()
    let finish: (value: songsApi.SongResponse) => void = () => {}
    vi.mocked(songsApi.restoreVersion).mockReturnValue(new Promise((resolve) => (finish = resolve)))
    const { history, songId, onRestored } = setup()

    const pending = history.restore(version(1))
    await vi.waitFor(() => expect(songsApi.restoreVersion).toHaveBeenCalled())
    songId.value = 'b'
    finish(song('a', 3))
    await pending

    expect(store.current?.version).toBe(2)
    expect(onRestored).not.toHaveBeenCalled()
    expect(history.versions.value).toEqual([])
  })

  it('reports a failed restore and a failed reload after a restore', async () => {
    vi.mocked(songsApi.restoreVersion).mockRejectedValueOnce(new Error('Conflict'))
    const { history } = setup()

    await history.restore(version(1))
    expect(history.error.value).toBe('Conflict')
    expect(history.restoring.value).toBeNull()

    vi.mocked(songsApi.restoreVersion).mockResolvedValue(song('a', 3))
    vi.mocked(songsApi.listVersions).mockRejectedValue(new Error('Server down'))
    await history.restore(version(1))
    expect(history.error.value).toBe('Restored, but could not refresh history')
    expect(history.versions.value).toEqual([])
  })
})
