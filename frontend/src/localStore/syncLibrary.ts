import { ApiError } from '../api/client'
import { CURSOR_RESET, pullChanges, type SyncPage } from '../api/sync'
import type { LocalStore } from './localStore'

export interface SyncResult {
  /** Changes applied to the local copy. */
  changes: number
  /** Records removed because the server no longer has them. */
  removed: number
}

export type PullPage = (since: string | null) => Promise<SyncPage>

interface LockManagerLike {
  request<T>(name: string, callback: () => Promise<T>): Promise<T>
}

const LOCK_NAME = 'songbook-library-sync'

function isCursorReset(error: unknown): boolean {
  return error instanceof ApiError && error.status === 410 && error.code === CURSOR_RESET
}

async function pullAll(store: LocalStore, pull: PullPage): Promise<SyncResult> {
  let cursor = await store.getCursor()
  let changes = 0
  // The server asks for a fresh start only after a restore, so a second
  // request in the same run means something is wrong; it is not retried.
  let resetDone = false
  for (;;) {
    let page: SyncPage
    try {
      page = await pull(cursor)
    } catch (error) {
      if (!isCursorReset(error) || resetDone) throw error
      resetDone = true
      await store.startResync()
      cursor = null
      continue
    }
    if (page.has_more && page.changes.length === 0) {
      // Pulling again with the same cursor would loop for ever.
      throw new Error('The server sent an empty page of library changes but said more follow.')
    }
    await store.applyChanges(page.changes, page.cursor)
    changes += page.changes.length
    cursor = page.cursor
    if (!page.has_more) break
  }
  return { changes, removed: await store.dropUnconfirmed() }
}

/**
 * Bring the local library copy up to date with the server: the whole
 * library on the first run, only what changed after that.
 *
 * Runs wait for each other, also across tabs, because two runs writing
 * pages from the same cursor could leave an older copy of a record last.
 * Browsers without the Web Locks API (all current ones have it) run at once.
 * Errors propagate: the local copy stays as it was after the last
 * stored page, and the next run goes on from there.
 */
export function syncLibrary(store: LocalStore, pull: PullPage = pullChanges): Promise<SyncResult> {
  const locks = (globalThis.navigator as { locks?: LockManagerLike } | undefined)?.locks
  if (!locks) return pullAll(store, pull)
  return locks.request(LOCK_NAME, () => pullAll(store, pull))
}
