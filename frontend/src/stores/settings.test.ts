import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { GlobalSettings } from '../api/settings'
import { settings } from '../localStore/testData'
import { useAuthStore } from './auth'
import { useSettingsStore } from './settings'

const api = vi.hoisted(() => ({ getSettings: vi.fn(), updateSettings: vi.fn() }))
const library = vi.hoisted(() => ({ saveSettings: vi.fn(), clear: vi.fn(), read: vi.fn() }))

vi.mock('../api/settings', () => api)
vi.mock('../localStore/librarySync', () => ({ librarySync: library }))

beforeEach(() => {
  vi.clearAllMocks()
  library.saveSettings.mockResolvedValue(undefined)
  library.clear.mockResolvedValue(undefined)
  library.read.mockImplementation(async (fromServer: () => Promise<unknown>) => ({
    value: await fromServer(),
    fromDevice: false,
  }))
  vi.stubGlobal('localStorage', { removeItem: vi.fn() })
  setActivePinia(createPinia())
  useAuthStore().accessToken = 'token'
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('settings store', () => {
  it('keeps fetched settings for offline use', async () => {
    api.getSettings.mockResolvedValue(settings())

    await useSettingsStore().fetchSettings()

    expect(library.saveSettings).toHaveBeenCalledWith(settings())
  })

  it('does not keep settings that arrive after sign-out', async () => {
    let answer: (value: GlobalSettings) => void = () => undefined
    api.getSettings.mockReturnValue(
      new Promise<GlobalSettings>((resolve) => {
        answer = resolve
      }),
    )
    const fetched = useSettingsStore().fetchSettings()

    await useAuthStore().logout()
    answer(settings())
    await fetched

    expect(library.clear).toHaveBeenCalled()
    expect(library.saveSettings).not.toHaveBeenCalled()
  })

  it('uses the settings saved on the device when offline, without saving them again', async () => {
    library.read.mockResolvedValue({ value: settings(), fromDevice: true })
    const store = useSettingsStore()

    await store.fetchSettings()

    expect(store.settings).toEqual(settings())
    expect(api.getSettings).not.toHaveBeenCalled()
    expect(library.saveSettings).not.toHaveBeenCalled()
  })
})
