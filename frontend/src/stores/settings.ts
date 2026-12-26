import { defineStore } from 'pinia'
import * as settingsApi from '../api/settings'
import { librarySync } from '../localStore/librarySync'
import { useAuthStore } from './auth'

interface SettingsState {
  settings: settingsApi.GlobalSettings | null
  loading: boolean
  _fetchPromise: Promise<void> | null
  _fetchId: number
}

/**
 * Keep the settings for offline use. An answer that arrives after sign-out
 * is dropped: storing it would put server data back on the device.
 */
function keepOffline(settings: settingsApi.GlobalSettings): void {
  if (useAuthStore().isAuthenticated) void librarySync.saveSettings(settings)
}

export const useSettingsStore = defineStore('settings', {
  state: (): SettingsState => ({
    settings: null,
    loading: false,
    _fetchPromise: null,
    _fetchId: 0,
  }),
  getters: {
    transpose: (state) => state.settings?.transpose ?? 0,
    doubleColumn: (state) => state.settings?.double_column ?? false,
    font: (state) => state.settings?.font ?? 'DejaVu Sans Mono',
    fontSize: (state) => state.settings?.font_size ?? 9,
    displayMode: (state) => state.settings?.display_mode ?? 'above',
  },
  actions: {
    async fetchSettings() {
      if (this._fetchPromise) return this._fetchPromise
      const requestId = ++this._fetchId
      this.loading = true
      this._fetchPromise = (async () => {
        try {
          const read = await librarySync.read(
            () => settingsApi.getSettings(),
            (local) => local.getSettings(),
            'The settings are not saved on this device yet. Connect to the internet to load them.',
          )
          // Ignore a response that started before a settings update.
          if (requestId === this._fetchId) {
            this.settings = read.value
            if (!read.fromDevice) keepOffline(read.value)
          }
        } finally {
          this.loading = false
          this._fetchPromise = null
        }
      })()
      return this._fetchPromise
    },
    async updateSettings(data: settingsApi.GlobalSettingsUpdate) {
      // Invalidate any in-flight fetch so it cannot overwrite this update.
      const previous = this.settings
      const pendingFetch = this._fetchPromise
      this._fetchId += 1
      try {
        this.settings = await settingsApi.updateSettings(data)
        keepOffline(this.settings)
        return this.settings
      } catch (error) {
        // A failed write must not leave the store empty or stale. Restore the
        // last known value, then reconcile with a fresh fetch.
        if (previous) this.settings = previous
        if (pendingFetch) await pendingFetch.catch(() => undefined)
        await this.fetchSettings().catch(() => undefined)
        throw error
      }
    },
    async setTranspose(val: number) {
      await this.updateSettings({ transpose: val })
    },
    async setDoubleColumn(val: boolean) {
      await this.updateSettings({ double_column: val })
    },
    async setFont(val: string) {
      await this.updateSettings({ font: val })
    },
    async setFontSize(val: number) {
      await this.updateSettings({ font_size: val })
    },
    async setDisplayMode(val: string) {
      await this.updateSettings({ display_mode: val })
    },
  },
})
