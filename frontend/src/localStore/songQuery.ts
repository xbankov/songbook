import type { ListParams, SongListResponse, SongResponse } from '../api/songs'

// The server's defaults for the song list, so a device read without paging
// shows the same page.
const DEFAULT_LIMIT = 50
const SORT_FIELDS = ['title', 'artist', 'created_at', 'updated_at'] as const
type SortField = (typeof SORT_FIELDS)[number]

const collator = new Intl.Collator(undefined, { sensitivity: 'base' })

function contains(text: string, part: string): boolean {
  return text.toLocaleLowerCase().includes(part.toLocaleLowerCase())
}

function hasTag(song: SongResponse, name: string): boolean {
  return song.tags.includes(name)
}

function matches(song: SongResponse, params: ListParams): boolean {
  const { search, artist, tag, difficulty, genre, letter } = params
  if (search && !contains(song.title, search) && !contains(song.artist, search)) return false
  if (artist && !contains(song.artist, artist)) return false
  if (tag && !hasTag(song, tag.trim())) return false
  if (difficulty && !hasTag(song, `difficulty:${difficulty.trim().toLowerCase()}`)) return false
  if (genre && !hasTag(song, `genre:${genre.trim().toLowerCase()}`)) return false
  if (letter === '#') return !/^[A-Za-z]/.test(song.title)
  if (letter) return song.title.toLowerCase().startsWith(letter.toLowerCase())
  return true
}

function sortField(sort: string | undefined): SortField {
  if (sort === undefined) return 'updated_at'
  if ((SORT_FIELDS as readonly string[]).includes(sort)) return sort as SortField
  throw new Error(`Unknown sort field: ${sort}`)
}

function compareBy(field: SortField): (a: SongResponse, b: SongResponse) => number {
  if (field === 'title' || field === 'artist') return (a, b) => collator.compare(a[field], b[field])
  return (a, b) => Date.parse(a[field]) - Date.parse(b[field])
}

/**
 * Filter, sort and page the device's copy of the library the way the
 * server's song list does, so the library reads the same offline.
 */
export function querySongs(songs: SongResponse[], params: ListParams = {}): SongListResponse {
  const compare = compareBy(sortField(params.sort))
  const direction = params.order === 'asc' ? 1 : -1
  // Ties fall back to the id, as on the server, so pages never overlap.
  const sorted = songs
    .filter((song) => matches(song, params))
    .sort((a, b) => direction * (compare(a, b) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0)))
  const offset = params.offset ?? 0
  const limit = params.limit ?? DEFAULT_LIMIT
  return { items: sorted.slice(offset, offset + limit), total: sorted.length }
}
