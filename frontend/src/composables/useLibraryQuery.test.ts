import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { effectScope } from 'vue'
import * as songsApi from '../api/songs'
import { useSongStore } from '../stores/songs'
import { LIBRARY_PAGE_SIZE, pageWindow, useLibraryQuery } from './useLibraryQuery'

vi.mock('../api/songs', () => ({
  listSongs: vi.fn(),
}))
// These tests are about the requests sent online; reading the device copy is
// covered by the song store tests.
vi.mock('../localStore/librarySync', () => ({
  librarySync: {
    read: async <T>(fromServer: () => Promise<T>) => ({
      value: await fromServer(),
      fromDevice: false,
    }),
  },
}))

function respond(total: number) {
  vi.mocked(songsApi.listSongs).mockResolvedValue({
    items: [],
    total,
  } as unknown as Awaited<ReturnType<typeof songsApi.listSongs>>)
}

function lastParams() {
  return vi.mocked(songsApi.listSongs).mock.lastCall?.[0]
}

function setup() {
  const scope = effectScope()
  const query = scope.run(() => useLibraryQuery())!
  return { query, scope }
}

beforeEach(() => {
  setActivePinia(createPinia())
  respond(100)
})

afterEach(() => {
  vi.useRealTimers()
  vi.resetAllMocks()
})

describe('pageWindow', () => {
  it('shows up to five pages around the current one', () => {
    expect(pageWindow(1, 1)).toEqual([1])
    expect(pageWindow(1, 10)).toEqual([1, 2, 3, 4, 5])
    expect(pageWindow(6, 10)).toEqual([4, 5, 6, 7, 8])
    expect(pageWindow(10, 10)).toEqual([8, 9, 10])
  })
})

describe('useLibraryQuery', () => {
  it('requests the current page with the filters and sort order', async () => {
    const { query } = setup()
    query.search.value = 'love'
    query.difficulty.value = 'easy'
    query.page.value = 3
    await query.fetchPage()

    expect(lastParams()).toEqual({
      search: 'love',
      artist: undefined,
      difficulty: 'easy',
      genre: undefined,
      letter: undefined,
      sort: 'updated_at',
      order: 'desc',
      limit: LIBRARY_PAGE_SIZE,
      offset: 2 * LIBRARY_PAGE_SIZE,
    })
  })

  it('counts pages from the total and has at least one', async () => {
    const { query } = setup()
    expect(query.totalPages.value).toBe(1)
    await query.fetchPage()
    expect(query.totalPages.value).toBe(4)
  })

  it('moves to the last page when the library shrank', async () => {
    const { query } = setup()
    query.page.value = 4
    respond(30)
    await query.fetchPage()

    expect(query.page.value).toBe(2)
    expect(songsApi.listSongs).toHaveBeenCalledTimes(2)
    expect(lastParams()?.offset).toBe(LIBRARY_PAGE_SIZE)
  })

  it('keeps a page change inside the page range', async () => {
    const { query } = setup()
    await query.fetchPage()
    query.goToPage(9)
    expect(query.page.value).toBe(4)
    await vi.waitFor(() => expect(useSongStore().loading).toBe(false))
    query.goToPage(0)
    expect(query.page.value).toBe(1)
  })

  it('ignores a page change while a page is loading', () => {
    const { query } = setup()
    useSongStore().loading = true
    query.goToPage(2)
    expect(query.page.value).toBe(1)
    expect(songsApi.listSongs).not.toHaveBeenCalled()
  })

  it('waits for typing to pause before searching from the first page', async () => {
    vi.useFakeTimers()
    const { query } = setup()
    query.page.value = 3
    query.search.value = 'a'
    void query.applyFilters()
    query.search.value = 'ab'
    void query.applyFilters()
    expect(songsApi.listSongs).not.toHaveBeenCalled()

    await vi.advanceTimersByTimeAsync(300)
    expect(songsApi.listSongs).toHaveBeenCalledTimes(1)
    expect(lastParams()).toMatchObject({ search: 'ab', offset: 0 })
    expect(query.page.value).toBe(1)
  })

  it('toggles a letter filter', async () => {
    vi.useFakeTimers()
    const { query } = setup()
    query.setLetter('B')
    expect(query.letter.value).toBe('B')
    expect(query.hasFilters.value).toBe(true)
    await vi.advanceTimersByTimeAsync(300)
    expect(lastParams()?.letter).toBe('B')

    query.setLetter('B')
    expect(query.letter.value).toBe('')
    expect(query.hasFilters.value).toBe(false)
  })

  it('clears every filter and reloads the first page', async () => {
    const { query } = setup()
    query.search.value = 'x'
    query.artist.value = 'y'
    query.difficulty.value = 'hard'
    query.genre.value = 'rock'
    query.letter.value = 'C'
    query.page.value = 2
    query.clearFilters()

    expect(query.hasFilters.value).toBe(false)
    expect(query.page.value).toBe(1)
    expect(lastParams()).toMatchObject({
      search: undefined,
      artist: undefined,
      difficulty: undefined,
      genre: undefined,
      letter: undefined,
      offset: 0,
    })
  })
})
