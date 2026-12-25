import { describe, expect, it, vi } from 'vitest'

import { listSongbookSummaries, songbookDetail } from './songbookCopy'
import { song, songbook } from './testData'

function changedAt(id: string, updatedAt: string) {
  return { ...songbook(id, ['a']), updated_at: updatedAt }
}

describe('listSongbookSummaries', () => {
  it('lists the latest change first, ties by id', () => {
    const books = [
      changedAt('b', '2026-01-01T00:00:00Z'),
      changedAt('c', '2026-03-01T00:00:00Z'),
      changedAt('a', '2026-01-01T00:00:00Z'),
    ]

    expect(listSongbookSummaries(books).map((book) => book.id)).toEqual(['c', 'a', 'b'])
    expect(books.map((book) => book.id)).toEqual(['b', 'c', 'a'])
  })

  it('compares change times as dates, not as text', () => {
    const books = [
      changedAt('whole', '2026-01-01T00:00:00Z'),
      changedAt('later', '2026-01-01T00:00:00.500Z'),
    ]

    expect(listSongbookSummaries(books).map((book) => book.id)).toEqual(['later', 'whole'])
  })

  it('leaves out the fields only the sync feed sends', () => {
    const [book] = listSongbookSummaries([songbook('a', ['x'])])

    expect(book).not.toHaveProperty('entries')
    expect(book).not.toHaveProperty('chord_diagrams')
    expect(book.name).toBe('Book a')
  })

  it('returns an empty list for an empty copy', () => {
    expect(listSongbookSummaries([])).toEqual([])
  })
})

describe('songbookDetail', () => {
  it('adds each entry its song, position and songbook', async () => {
    const songs: Record<string, ReturnType<typeof song>> = { x: song('x'), y: song('y') }
    const getSong = vi.fn(async (id: string) => songs[id] ?? null)

    const detail = await songbookDetail(songbook('book', ['y', 'x']), getSong)

    expect(detail.entries).toEqual([
      expect.objectContaining({
        song_id: 'y',
        songbook_id: 'book',
        sort_order: 0,
        song: song('y'),
      }),
      expect.objectContaining({
        song_id: 'x',
        songbook_id: 'book',
        sort_order: 1,
        song: song('x'),
      }),
    ])
    expect(detail).not.toHaveProperty('chord_diagrams')
  })

  it('leaves out entries whose song is not on the device', async () => {
    const detail = await songbookDetail(songbook('book', ['gone', 'x']), async (id) =>
      id === 'x' ? song('x') : null,
    )

    expect(detail.entries.map((entry) => entry.song_id)).toEqual(['x'])
  })

  it('rejects when a song cannot be read', async () => {
    await expect(
      songbookDetail(songbook('book', ['x']), () => Promise.reject(new Error('broken'))),
    ).rejects.toThrow('broken')
  })
})
