import { defineStore } from 'pinia'
import * as songbooksApi from '../api/songbooks'
import { librarySync } from '../localStore/librarySync'
import { listSongbookSummaries, songbookDetail } from '../localStore/songbookCopy'

interface SongbookState {
  songbooks: songbooksApi.SongbookResponse[]
  current: songbooksApi.SongbookDetailResponse | null
  // True when `songbooks` is the device's copy, read while offline.
  songbooksFromDevice: boolean
  // True when `current` is the device's copy. Only a whole songbook from the
  // server ends it: an edit's answer updates some fields, the rest stay old.
  currentFromDevice: boolean
  loading: boolean
}

export const useSongbookStore = defineStore('songbooks', {
  state: (): SongbookState => ({
    songbooks: [],
    current: null,
    songbooksFromDevice: false,
    currentFromDevice: false,
    loading: false,
  }),
  actions: {
    /** Load the songbook list. Rejects with a message for the user when it fails. */
    async fetchSongbooks() {
      this.loading = true
      try {
        const read = await librarySync.read(
          () => songbooksApi.listSongbooks(),
          // Before the first page of the download is stored there is no library to show.
          async (local) =>
            (await local.getCursor()) === null
              ? null
              : listSongbookSummaries(await local.listSongbooks()),
          'Your songbooks are not saved on this device yet. Connect to the internet to load them.',
        )
        this.songbooks = read.value
        this.songbooksFromDevice = read.fromDevice
      } catch (e: unknown) {
        // An empty list, so an old list is not shown as if it were current.
        this.songbooks = []
        this.songbooksFromDevice = false
        throw e
      } finally {
        this.loading = false
      }
    },
    /** Load one songbook with its songs. Rejects with a message for the user when it fails. */
    async fetchSongbook(id: string) {
      this.loading = true
      try {
        const read = await librarySync.read(
          () => songbooksApi.getSongbook(id),
          async (local) => {
            const book = await local.getSongbook(id)
            return book && songbookDetail(book, (songId) => local.getSong(songId))
          },
          'This songbook is not saved on this device yet. Connect to the internet to open it.',
        )
        this.current = read.value
        this.currentFromDevice = read.fromDevice
      } catch (e: unknown) {
        // Never leave the previous songbook on screen under the new one's address.
        this.current = null
        this.currentFromDevice = false
        throw e
      } finally {
        this.loading = false
      }
    },
    async createSongbook(data: songbooksApi.SongbookCreate) {
      const sb = await songbooksApi.createSongbook(data)
      this.songbooks.push(sb)
      return sb
    },
    async updateSongbook(id: string, data: songbooksApi.SongbookUpdate) {
      const sb = await songbooksApi.updateSongbook(id, data)
      this.applyUpdate(sb)
      return sb
    },
    async uploadCoverImage(id: string, file: File) {
      this.applyUpdate(await songbooksApi.uploadCoverImage(id, file))
    },
    async deleteCoverImage(id: string) {
      this.applyUpdate(await songbooksApi.deleteCoverImage(id))
    },
    /** Show a songbook the server returned in the list and the open page. */
    applyUpdate(sb: songbooksApi.SongbookResponse) {
      const idx = this.songbooks.findIndex((item) => item.id === sb.id)
      if (idx >= 0) this.songbooks[idx] = sb
      if (this.current?.id === sb.id) {
        this.current = { ...this.current, ...sb }
      }
    },
    async deleteSongbook(id: string) {
      await songbooksApi.deleteSongbook(id)
      this.songbooks = this.songbooks.filter((item) => item.id !== id)
      if (this.current?.id === id) {
        this.current = null
        this.currentFromDevice = false
      }
    },
    async addSong(songbookId: string, songId: string) {
      const entry = await songbooksApi.addSongToSongbook(songbookId, songId)
      if (this.current?.id === songbookId) {
        this.current.entries.push(entry)
      }
      return entry
    },
    async removeSong(songbookId: string, entryId: string) {
      await songbooksApi.removeSongFromSongbook(songbookId, entryId)
      if (this.current?.id === songbookId) {
        this.current.entries = this.current.entries.filter((e) => e.id !== entryId)
      }
    },
    async updateEntry(songbookId: string, entryId: string, data: songbooksApi.SongbookEntryUpdate) {
      const entry = await songbooksApi.updateSongbookEntry(songbookId, entryId, data)
      if (this.current?.id === songbookId) {
        const idx = this.current.entries.findIndex((e) => e.id === entryId)
        if (idx >= 0) this.current.entries[idx] = entry
      }
      return entry
    },
    async reorderEntries(songbookId: string, entryIds: string[]) {
      const book = await songbooksApi.reorderSongbook(songbookId, entryIds)
      if (this.current?.id === songbookId) {
        this.current = book
        this.currentFromDevice = false
      }
      return book
    },
  },
})
