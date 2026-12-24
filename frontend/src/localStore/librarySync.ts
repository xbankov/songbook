import { reactive } from 'vue'

import { apiBase } from '../api/server'
import type { GlobalSettings } from '../api/settings'
import { pullChanges } from '../api/sync'
import { openIndexedDbStore } from './indexedDbStore'
import type { LocalStore } from './localStore'
import { type PullPage, type SyncResult, pullLibrary, withLibraryLock } from './syncLibrary'

export interface LibrarySyncOptions {
  openStore: () => Promise<LocalStore>
  pull: PullPage
  /** The origin of the server the app talks to. */
  server: () => string
  isOnline: () => boolean
}

export interface LibrarySyncState {
  syncing: boolean
  /** What went wrong in the last failed step, for the user; null when it worked. */
  error: string | null
}

/** A value read from the server, or from the device's copy when the server cannot be reached. */
export interface OfflineRead<T> {
  value: T
  /** True when the value is the device's copy, which may be behind the server. */
  fromDevice: boolean
}

/** Asked for something offline that the device's copy does not hold. */
export class NotOnDeviceError extends Error {
  constructor(message: string) {
    super(message)
    this.name = 'NotOnDeviceError'
  }
}

export interface LibrarySync {
  readonly state: LibrarySyncState
  /**
   * Read from the server while the device is online, and from the device's
   * copy when it is offline or the request cannot reach the server. Any
   * other failure, such as a 404, is the server's answer and is rethrown.
   * Unlike the other methods it rejects, because the caller shows the
   * error: `missing` is the message when the copy does not hold the value.
   */
  read<T>(
    fromServer: () => Promise<T>,
    fromDevice: (local: LocalStore) => Promise<T | null>,
    missing: string,
  ): Promise<OfflineRead<T>>
  /**
   * Download what changed on the server since the last run. Skipped while
   * the device is offline; a run already going on is shared.
   */
  refresh(): Promise<SyncResult | null>
  saveSettings(settings: GlobalSettings): Promise<void>
  /**
   * Remove the local copy, for example when the user signs out. A download
   * going on stops before its next page.
   */
  clear(): Promise<void>
}

/**
 * `fetch` rejects with a `TypeError` only when no response arrived: the
 * device is offline, the server is down or the connection broke.
 */
export function isNetworkFailure(error: unknown): boolean {
  return error instanceof TypeError
}

function messageOf(error: unknown): string {
  return error instanceof Error && error.message ? error.message : String(error)
}

/**
 * Keep the device's library copy in step with the server and the session.
 *
 * Its methods run in the background, so they are where failures stop: they
 * never reject, but log the error and put a message in `state.error` for the
 * app to show. The copy stays as it was, and the next refresh tries again.
 */
export function createLibrarySync(options: LibrarySyncOptions): LibrarySync {
  const state = reactive<LibrarySyncState>({ syncing: false, error: null })
  let opened: Promise<LocalStore> | null = null
  let running: Promise<SyncResult | null> | null = null
  // Stops the running download when the copy is cleared.
  let stopRunning: AbortController | null = null
  // Counts clears, so a refresh that waited for the lock while the user
  // signed out does not download the library again.
  let clears = 0
  // The step that set `state.error`; only that step working again clears it.
  let failedStep: string | null = null

  function store(): Promise<LocalStore> {
    if (!opened) {
      opened = options.openStore()
      // Let the next call try again instead of keeping the failure.
      opened.catch(() => {
        opened = null
      })
    }
    return opened
  }

  /** Empty a copy that came from another server. Call it inside the lock. */
  async function claim(local: LocalStore): Promise<void> {
    const server = options.server()
    if ((await local.getServer()) !== server) await local.reset(server)
  }

  async function report<T>(what: string, task: () => Promise<T>): Promise<T | null> {
    try {
      const result = await task()
      if (failedStep === what) {
        failedStep = null
        state.error = null
      }
      return result
    } catch (error) {
      console.error(`${what} failed`, error)
      failedStep = what
      state.error = `${what} failed: ${messageOf(error)}`
      return null
    }
  }

  async function runRefresh(): Promise<SyncResult | null> {
    const startedAfter = clears
    const stop = new AbortController()
    stopRunning = stop
    state.syncing = true
    try {
      return await report('Updating the offline copy of your library', async () => {
        const local = await store()
        return withLibraryLock(async () => {
          if (clears !== startedAfter) return null
          await claim(local)
          try {
            return await pullLibrary(local, options.pull, stop.signal)
          } catch (error) {
            // Stopped by a clear: the copy is going away, so it is no failure.
            if (stop.signal.aborted) return null
            throw error
          }
        })
      })
    } finally {
      state.syncing = false
      running = null
      if (stopRunning === stop) stopRunning = null
    }
  }

  /** The copy's value, or null when the copy is empty or from another server. */
  async function readDevice<T>(
    fromDevice: (local: LocalStore) => Promise<T | null>,
  ): Promise<T | null> {
    const local = await store()
    if ((await local.getServer()) !== options.server()) return null
    return fromDevice(local)
  }

  return {
    state,

    async read(fromServer, fromDevice, missing) {
      if (options.isOnline()) {
        try {
          return { value: await fromServer(), fromDevice: false }
        } catch (error) {
          if (!isNetworkFailure(error)) throw error
          console.warn('The server could not be reached; reading the copy on this device', error)
          const value = await readDevice(fromDevice).catch((deviceError: unknown) => {
            // The server being out of reach is the cause the user can act on;
            // a broken device copy on top of it would only confuse them.
            console.error('The copy on this device could not be read', deviceError)
            throw error
          })
          if (value === null) throw error
          return { value, fromDevice: true }
        }
      }
      const value = await readDevice(fromDevice)
      if (value === null) throw new NotOnDeviceError(missing)
      return { value, fromDevice: true }
    },

    refresh() {
      if (!options.isOnline()) return Promise.resolve(null)
      running ??= runRefresh()
      return running
    },

    async saveSettings(settings) {
      await report('Saving the settings for offline use', async () => {
        const local = await store()
        await withLibraryLock(async () => {
          await claim(local)
          await local.saveSettings(settings)
        })
      })
    },

    async clear() {
      // Counted and stopped before the first await, so a caller can start a
      // clear and then drop the login without a download racing it.
      clears += 1
      stopRunning?.abort()
      const removed = await report('Removing the offline copy of your library', async () => {
        const local = await store()
        await withLibraryLock(() => local.reset(null))
        return true
      })
      // An earlier error is about a copy that is gone now.
      if (removed) {
        failedStep = null
        state.error = null
      }
    },
  }
}

/** The app's library copy, kept in IndexedDB on this device. */
export const librarySync = createLibrarySync({
  openStore: () => openIndexedDbStore(),
  pull: pullChanges,
  // The web app shares the server's origin; the Android app has it set.
  server: () => apiBase() || window.location.origin,
  isOnline: () => navigator.onLine,
})
