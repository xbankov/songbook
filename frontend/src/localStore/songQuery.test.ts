import { describe, expect, it } from 'vitest'

import type { SongResponse } from '../api/songs'
import { querySongs } from './songQuery'
import { song } from './testData'

function make(id: string, fields: Partial<SongResponse>): SongResponse {
  return { ...song(id), ...fields }
}

const library = [
  make('a', {
    title: 'Amazing Grace',
    artist: 'John Newton',
    tags: ['difficulty:easy', 'genre:gospel'],
    updated_at: '2026-01-03T00:00:00Z',
  }),
  make('b', {
    title: 'blue Moon',
    artist: 'Rodgers',
    tags: ['genre:jazz'],
    updated_at: '2026-01-01T00:00:00Z',
  }),
  make('c', {
    title: '99 Bottles',
    artist: 'Folk',
    tags: ['difficulty:easy', 'camp'],
    updated_at: '2026-01-02T00:00:00Z',
  }),
  make('d', { title: 'Čerešne', artist: 'Ľudová', tags: [], updated_at: '2026-01-02T00:00:00Z' }),
]

function ids(result: { items: SongResponse[] }): string[] {
  return result.items.map((item) => item.id)
}

describe('querySongs', () => {
  it('lists the most recently updated first by default, ties by id', () => {
    expect(ids(querySongs(library))).toEqual(['a', 'd', 'c', 'b'])
  })

  it('searches title and artist without regard to case', () => {
    expect(ids(querySongs(library, { search: 'GRACE' }))).toEqual(['a'])
    expect(ids(querySongs(library, { search: 'rodg' }))).toEqual(['b'])
    expect(ids(querySongs(library, { search: 'ľud' }))).toEqual(['d'])
  })

  it('filters by artist, tag, difficulty and genre', () => {
    expect(ids(querySongs(library, { artist: 'newton' }))).toEqual(['a'])
    expect(ids(querySongs(library, { tag: ' camp ' }))).toEqual(['c'])
    expect(ids(querySongs(library, { difficulty: 'Easy', sort: 'title', order: 'asc' }))).toEqual([
      'c',
      'a',
    ])
    expect(ids(querySongs(library, { genre: 'jazz' }))).toEqual(['b'])
  })

  it('filters by first letter, with # for titles that do not start with A to Z', () => {
    expect(ids(querySongs(library, { letter: 'B' }))).toEqual(['b'])
    expect(ids(querySongs(library, { letter: '#', sort: 'title', order: 'asc' }))).toEqual([
      'c',
      'd',
    ])
  })

  it('sorts by title without regard to case or accents', () => {
    expect(ids(querySongs(library, { sort: 'title', order: 'asc' }))).toEqual(['c', 'a', 'b', 'd'])
    expect(ids(querySongs(library, { sort: 'title', order: 'desc' }))).toEqual(['d', 'b', 'a', 'c'])
  })

  it('returns one page and the total of all matches', () => {
    const result = querySongs(library, { sort: 'title', order: 'asc', limit: 2, offset: 2 })

    expect(ids(result)).toEqual(['b', 'd'])
    expect(result.total).toBe(4)
  })

  it('returns an empty page past the end', () => {
    expect(querySongs(library, { limit: 2, offset: 10 })).toEqual({ items: [], total: 4 })
  })

  it('rejects a sort field the server does not know', () => {
    expect(() => querySongs(library, { sort: 'body' })).toThrow('Unknown sort field: body')
  })

  it('does not change the stored list', () => {
    const copy = [...library]
    querySongs(library, { sort: 'title' })
    expect(library).toEqual(copy)
  })
})
