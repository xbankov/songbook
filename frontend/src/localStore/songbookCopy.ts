import type { SongbookDetailResponse, SongbookResponse } from '../api/songbooks'
import type { SongResponse } from '../api/songs'
import type { SyncSongbook } from '../api/sync'

/** A songbook without the fields only the sync feed sends. */
function summary(book: SyncSongbook): SongbookResponse {
  const { chord_diagrams, entries, ...rest } = book
  return rest
}

/**
 * The songbook list as the server sends it by default: the latest change
 * first. Ties sort by id, so the order does not change between reads.
 * Times are compared as dates, because the server leaves out zero fractions
 * of a second and the texts would then sort wrong.
 */
export function listSongbookSummaries(books: SyncSongbook[]): SongbookResponse[] {
  return [...books]
    .sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at) || a.id.localeCompare(b.id))
    .map(summary)
}

/**
 * A songbook page built from the device copy, in the shape the server sends.
 *
 * An entry whose song the copy does not hold is left out: the server leaves
 * out entries of deleted songs too, and the copy drops songs once the server
 * deletes them.
 */
export async function songbookDetail(
  book: SyncSongbook,
  getSong: (id: string) => Promise<SongResponse | null>,
): Promise<SongbookDetailResponse> {
  const songs = await Promise.all(book.entries.map((entry) => getSong(entry.song_id)))
  const entries = book.entries.flatMap((entry, index) => {
    const song = songs[index]
    if (!song) return []
    // The feed sends entries in order, so the position is the sort order.
    return [{ ...entry, songbook_id: book.id, sort_order: index, song }]
  })
  return { ...summary(book), entries }
}
