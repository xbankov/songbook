import { defineStore } from 'pinia'
import * as songsApi from '../api/songs'
import { librarySync } from '../localStore/librarySync'
import { querySongs } from '../localStore/songQuery'

interface SongState {
  songs: songsApi.SongResponse[]
  current: songsApi.SongResponse | null
  // The song last read from the device's copy. Kept by identity, so any
  // server answer put into `current` (an edit, a restore) ends the offline view.
  _deviceCopy: songsApi.SongResponse | null
  // True when `songs` is the device's copy, read while offline.
  songsFromDevice: boolean
  loading: boolean
  error: string | null
  total: number
  _listRequestId: number
}

export const useSongStore = defineStore('songs', {
  state: (): SongState => ({
    songs: [],
    current: null,
    _deviceCopy: null,
    songsFromDevice: false,
    loading: false,
    error: null,
    total: 0,
    _listRequestId: 0,
  }),
  getters: {
    /** True when the open song is the copy saved on the device, read while offline. */
    currentFromDevice: (state) => state.current !== null && state.current === state._deviceCopy,
  },
  actions: {
    async fetchSongs(params?: songsApi.ListParams) {
      const requestId = ++this._listRequestId
      this.loading = true
      this.error = null
      try {
        const read = await librarySync.read(
          () => songsApi.listSongs(params),
          // Before the first page of the download is stored there is no library to show.
          async (local) =>
            (await local.getCursor()) === null ? null : querySongs(await local.listSongs(), params),
          'Your library is not saved on this device yet. Connect to the internet to load it.',
        )
        if (requestId === this._listRequestId) {
          this.songs = read.value.items
          this.total = read.value.total
          this.songsFromDevice = read.fromDevice
        }
      } catch (e: unknown) {
        if (requestId === this._listRequestId) {
          // An empty list, so the old page is not shown as if it were current.
          this.songs = []
          this.total = 0
          this.songsFromDevice = false
          this.error = e instanceof Error ? e.message : 'Failed to load songs'
        }
      } finally {
        if (requestId === this._listRequestId) {
          this.loading = false
        }
      }
    },
    async fetchSong(id: string) {
      this.loading = true
      this.error = null
      try {
        const read = await librarySync.read(
          () => songsApi.getSong(id),
          (local) => local.getSong(id),
          'This song is not saved on this device yet. Connect to the internet to open it.',
        )
        this.current = read.value
        this._deviceCopy = read.fromDevice ? this.current : null
      } catch (e: unknown) {
        // Never leave the previous song on screen under the new song's address.
        this.current = null
        this._deviceCopy = null
        this.error = e instanceof Error ? e.message : 'Failed to load song'
      } finally {
        this.loading = false
      }
    },
    async createSong(data: songsApi.SongCreate) {
      this._listRequestId += 1
      const song = await songsApi.createSong(data)
      this.songs.unshift(song)
      return song
    },
    async updateSong(id: string, data: Partial<songsApi.SongCreate>) {
      const song = await songsApi.updateSong(id, data)
      const idx = this.songs.findIndex((s) => s.id === id)
      if (idx >= 0) this.songs[idx] = song
      if (this.current?.id === id) this.current = song
      return song
    },
    async deleteSong(id: string) {
      this._listRequestId += 1
      await songsApi.deleteSong(id)
      this.songs = this.songs.filter((s) => s.id !== id)
      if (this.current?.id === id) this.current = null
    },
    async importSong(url: string) {
      this._listRequestId += 1
      const song = await songsApi.importSong(url)
      this.songs.unshift(song)
      return song
    },
    async transposeSong(id: string, interval: number) {
      const song = await songsApi.transposeSong(id, interval)
      const idx = this.songs.findIndex((s) => s.id === id)
      if (idx >= 0) this.songs[idx] = song
      if (this.current?.id === id) this.current = song
      return song
    },
    async bulkImport(text: string) {
      this._listRequestId += 1
      return songsApi.bulkImport(text)
    },
  },
})
