import { apiGet } from './client'
import type { SongbookResponse } from './songbooks'
import type { SongResponse } from './songs'

/** One songbook entry as the sync feed sends it; its list position is its order. */
export interface SyncSongbookEntry {
  id: string
  song_id: string
  transpose: number
  double_column: number
  /** Capo for this songbook only; null follows the song's capo. */
  capo: number | null
}

export interface SyncSongbook extends SongbookResponse {
  chord_diagrams: string
  entries: SyncSongbookEntry[]
}

export type SyncUpsert =
  | { type: 'song'; id: string; op: 'upsert'; seq: number; data: SongResponse }
  | { type: 'songbook'; id: string; op: 'upsert'; seq: number; data: SyncSongbook }

export interface SyncDelete {
  type: 'song' | 'songbook'
  id: string
  op: 'delete'
  seq: number
  deleted_at: string
}

export type SyncChange = SyncUpsert | SyncDelete

export interface SyncPage {
  cursor: string
  has_more: boolean
  changes: SyncChange[]
}

/** The error code of a `410` that asks the client to sync again from the start. */
export const CURSOR_RESET = 'cursor_reset'

/** One page of library changes after `since`; null asks for the whole library. */
export function pullChanges(since: string | null, limit?: number): Promise<SyncPage> {
  return apiGet('/api/sync/changes', { since: since ?? undefined, limit })
}
