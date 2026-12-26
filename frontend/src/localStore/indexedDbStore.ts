import type { GlobalSettings } from '../api/settings'
import type { SongResponse } from '../api/songs'
import type { SyncChange, SyncSongbook } from '../api/sync'
import type { LocalStore } from './localStore'

export const DATABASE_NAME = 'songbook-library'
const DATABASE_VERSION = 1

const SONGS = 'songs'
const SONGBOOKS = 'songbooks'
const META = 'meta'
// Keys of records kept from before a sync from the start that the server
// has not sent again yet. Kept in the database, so an interrupted sync
// still removes them once a later one finishes.
const UNCONFIRMED = 'unconfirmed'
const CURSOR_KEY = 'cursor'
const SETTINGS_KEY = 'settings'
const SERVER_KEY = 'server'
const ALL_STORES = [SONGS, SONGBOOKS, META, UNCONFIRMED]

type RecordType = SyncChange['type']

function storeOf(type: RecordType): typeof SONGS | typeof SONGBOOKS {
  return type === 'song' ? SONGS : SONGBOOKS
}

function unconfirmedKey(type: RecordType, id: string): string {
  return `${type}:${id}`
}

function requestResult<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => {
      resolve(request.result)
    }
    request.onerror = () => {
      reject(request.error ?? new Error('The local library request failed.'))
    }
  })
}

/** Every record is stored under a string key, although IndexedDB allows other types. */
function stringKeys(store: IDBObjectStore): Promise<string[]> {
  return requestResult(store.getAllKeys() as IDBRequest<string[]>)
}

function transactionDone(transaction: IDBTransaction): Promise<void> {
  return new Promise((resolve, reject) => {
    transaction.oncomplete = () => {
      resolve()
    }
    transaction.onerror = () => {
      reject(transaction.error ?? new Error('The local library update failed.'))
    }
    transaction.onabort = () => {
      reject(transaction.error ?? new Error('The local library update was cancelled.'))
    }
  })
}

/**
 * Run the writes of one transaction and wait until it commits. A write that
 * throws at once, such as a record without an id, aborts the transaction:
 * otherwise the writes before it would still commit.
 */
async function writeTransaction<T>(
  db: IDBDatabase,
  stores: string[],
  write: (transaction: IDBTransaction) => T | Promise<T>,
): Promise<T> {
  const transaction = db.transaction(stores, 'readwrite')
  const done = transactionDone(transaction)
  let result: T
  try {
    result = await write(transaction)
  } catch (error) {
    try {
      transaction.abort()
    } catch (abortError) {
      // A failed request has already aborted the transaction.
      if (!(abortError instanceof DOMException && abortError.name === 'InvalidStateError')) {
        throw abortError
      }
    }
    // The abort rejects `done` too; the write's own error says more.
    await done.catch(() => undefined)
    throw error
  }
  await done
  return result
}

function upgrade(db: IDBDatabase): void {
  if (!db.objectStoreNames.contains(SONGS)) db.createObjectStore(SONGS, { keyPath: 'id' })
  if (!db.objectStoreNames.contains(SONGBOOKS)) db.createObjectStore(SONGBOOKS, { keyPath: 'id' })
  if (!db.objectStoreNames.contains(META)) db.createObjectStore(META)
  if (!db.objectStoreNames.contains(UNCONFIRMED)) db.createObjectStore(UNCONFIRMED)
}

function openDatabase(name: string, factory: IDBFactory): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = factory.open(name, DATABASE_VERSION)
    request.onupgradeneeded = () => {
      upgrade(request.result)
    }
    // Another tab still has an older version open. The open goes on once
    // that tab closes it, so this only waits; the log says why.
    request.onblocked = () => {
      console.warn('The local library is waiting for another Songbook tab to close it.')
    }
    request.onsuccess = () => {
      const db = request.result
      // Let a newer version of the app in another tab upgrade the database.
      db.onversionchange = () => {
        db.close()
      }
      resolve(db)
    }
    request.onerror = () => {
      reject(request.error ?? new Error('The local library request failed.'))
    }
  })
}

class IndexedDbStore implements LocalStore {
  constructor(private readonly db: IDBDatabase) {}

  private async get<T>(store: string, key: string): Promise<T | null> {
    const transaction = this.db.transaction(store, 'readonly')
    const value = await requestResult(transaction.objectStore(store).get(key))
    return (value as T | undefined) ?? null
  }

  private async getAll<T>(store: string): Promise<T[]> {
    const transaction = this.db.transaction(store, 'readonly')
    return (await requestResult(transaction.objectStore(store).getAll())) as T[]
  }

  getSong(id: string): Promise<SongResponse | null> {
    return this.get(SONGS, id)
  }

  listSongs(): Promise<SongResponse[]> {
    return this.getAll(SONGS)
  }

  getSongbook(id: string): Promise<SyncSongbook | null> {
    return this.get(SONGBOOKS, id)
  }

  listSongbooks(): Promise<SyncSongbook[]> {
    return this.getAll(SONGBOOKS)
  }

  getCursor(): Promise<string | null> {
    return this.get(META, CURSOR_KEY)
  }

  applyChanges(changes: SyncChange[], cursor: string): Promise<void> {
    return writeTransaction(this.db, ALL_STORES, (transaction) => {
      const unconfirmed = transaction.objectStore(UNCONFIRMED)
      for (const change of changes) {
        const records = transaction.objectStore(storeOf(change.type))
        if (change.op === 'upsert') {
          records.put(change.data)
        } else {
          records.delete(change.id)
        }
        unconfirmed.delete(unconfirmedKey(change.type, change.id))
      }
      transaction.objectStore(META).put(cursor, CURSOR_KEY)
    })
  }

  startResync(): Promise<void> {
    return writeTransaction(this.db, ALL_STORES, async (transaction) => {
      const unconfirmed = transaction.objectStore(UNCONFIRMED)
      const [songIds, songbookIds] = await Promise.all([
        stringKeys(transaction.objectStore(SONGS)),
        stringKeys(transaction.objectStore(SONGBOOKS)),
      ])
      songIds.forEach((id) => unconfirmed.put(true, unconfirmedKey('song', id)))
      songbookIds.forEach((id) => unconfirmed.put(true, unconfirmedKey('songbook', id)))
      transaction.objectStore(META).delete(CURSOR_KEY)
    })
  }

  dropUnconfirmed(): Promise<number> {
    return writeTransaction(this.db, ALL_STORES, async (transaction) => {
      const unconfirmed = transaction.objectStore(UNCONFIRMED)
      const keys = await stringKeys(unconfirmed)
      for (const key of keys) {
        const split = key.indexOf(':')
        const type = key.slice(0, split) as RecordType
        transaction.objectStore(storeOf(type)).delete(key.slice(split + 1))
      }
      unconfirmed.clear()
      return keys.length
    })
  }

  getSettings(): Promise<GlobalSettings | null> {
    return this.get(META, SETTINGS_KEY)
  }

  saveSettings(settings: GlobalSettings): Promise<void> {
    return writeTransaction(this.db, [META], (transaction) => {
      transaction.objectStore(META).put(settings, SETTINGS_KEY)
    })
  }

  getServer(): Promise<string | null> {
    return this.get(META, SERVER_KEY)
  }

  reset(server: string | null): Promise<void> {
    return writeTransaction(this.db, ALL_STORES, (transaction) => {
      for (const name of ALL_STORES) transaction.objectStore(name).clear()
      if (server !== null) transaction.objectStore(META).put(server, SERVER_KEY)
    })
  }

  close(): void {
    this.db.close()
  }
}

/**
 * Open the library copy in IndexedDB. It works the same in the browser and
 * in the Android app's web view, which keeps IndexedDB on the device.
 */
export async function openIndexedDbStore(
  name: string = DATABASE_NAME,
  factory: IDBFactory = indexedDB,
): Promise<LocalStore> {
  return new IndexedDbStore(await openDatabase(name, factory))
}
