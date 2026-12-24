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

/**
 * Pull every page after the stored cursor into `store`. Callers hold the
 * library lock (see `withLibraryLock`); `syncLibrary` does that for them.
 *
 * `signal` stops the run before the next request, for example when the user signs out
 * and later requests would go out without a login. It rejects with the
 * signal's reason; the pages stored before it stay, a page that arrives
 * after it is not stored.
 */
export async function pullLibrary(
  store: LocalStore,
  pull: PullPage,
  signal?: AbortSignal,
): Promise<SyncResult> {
  let cursor = await store.getCursor()
  let changes = 0
  // The server asks for a fresh start only after a restore, so a second
  // request in the same run means something is wrong; it is not retried.
  let resetDone = false
  for (;;) {
    signal?.throwIfAborted()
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
    signal?.throwIfAborted()
    if (page.has_more && page.changes.length === 0) {
      // Pulling again with the same cursor would loop for ever.
      throw new Error('The server sent an empty page of library changes but said more follow.')
    }
    await store.applyChanges(page.changes, page.cursor)
    changes += page.changes.length
    cursor = page.cursor
    if (!page.has_more) break
  }
  signal?.throwIfAborted()
  return { changes, removed: await store.dropUnconfirmed() }
}

/**
 * Run `task` while no other tab or task changes the local library copy.
 * Browsers without the Web Locks API (all current ones have it) run it at
 * once. The lock is not re-entrant: `task` must not ask for it again.
 */
export function withLibraryLock<T>(task: () => Promise<T>): Promise<T> {
  const locks = (globalThis.navigator as { locks?: LockManagerLike } | undefined)?.locks
  if (!locks) return task()
  return locks.request(LOCK_NAME, task)
}

/**
 * Bring the local library copy up to date with the server: the whole
 * library on the first run, only what changed after that.
 *
 * Runs wait for each other, also across tabs, because two runs writing
 * pages from the same cursor could leave an older copy of a record last.
 * Errors propagate: the local copy stays as it was after the last
 * stored page, and the next run goes on from there.
 */
export function syncLibrary(store: LocalStore, pull: PullPage = pullChanges): Promise<SyncResult> {
  return withLibraryLock(() => pullLibrary(store, pull))
}
