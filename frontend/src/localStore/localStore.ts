import type { GlobalSettings } from '../api/settings'
import type { SongResponse } from '../api/songs'
import type { SyncChange, SyncSongbook } from '../api/sync'

/**
 * The library copy kept on the device, so songs and songbooks can be read
 * without a connection.
 *
 * The app talks only to this interface, so the browser and the Android app
 * share one code path whatever the storage behind it is. Records arrive only
 * through `applyChanges`, as the server's sync feed sends them.
 */
export interface LocalStore {
  getSong(id: string): Promise<SongResponse | null>
  listSongs(): Promise<SongResponse[]>
  getSongbook(id: string): Promise<SyncSongbook | null>
  listSongbooks(): Promise<SyncSongbook[]>

  /** The cursor of the last applied page, or null before the first sync. */
  getCursor(): Promise<string | null>

  /**
   * Store one page of the feed and its cursor in one transaction, so the
   * cursor never points past changes that were not stored. Changes are
   * applied in feed order without comparing versions, so a later change to a
   * record replaces an earlier one. Callers must not run two syncs at once;
   * `syncLibrary` holds a lock for that.
   */
  applyChanges(changes: SyncChange[], cursor: string): Promise<void>

  /**
   * Prepare a sync from the start after the server dropped the cursor. The
   * records stay readable meanwhile, but are marked as unconfirmed.
   */
  startResync(): Promise<void>

  /**
   * Remove the records the last sync from the start did not send again: the
   * server no longer has them. Returns how many were removed.
   */
  dropUnconfirmed(): Promise<number>

  /** The settings as the server last sent them, or null before they are stored. */
  getSettings(): Promise<GlobalSettings | null>
  saveSettings(settings: GlobalSettings): Promise<void>

  /**
   * The server the copy was downloaded from, or null when it is empty. A copy
   * from another server must not be shown or synced with this one's cursor.
   */
  getServer(): Promise<string | null>

  /**
   * Remove all records, settings and the cursor, and mark the empty copy as
   * belonging to `server` (null: to no server, as after signing out).
   */
  reset(server: string | null): Promise<void>

  close(): void
}
