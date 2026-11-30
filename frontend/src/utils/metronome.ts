export interface MetronomeSettings {
  bpm: number
  beats: number
  accent: boolean
  volume: number
}

export const MIN_BPM = 30
export const MAX_BPM = 300
export const MIN_BEATS = 2
export const MAX_BEATS = 6
export const STORAGE_KEY = 'metronome:settings'

export const DEFAULT_SETTINGS: MetronomeSettings = {
  bpm: 100,
  beats: 4,
  accent: true,
  volume: 0.7,
}

export function clampBpm(value: number): number {
  if (!Number.isFinite(value)) return DEFAULT_SETTINGS.bpm
  return Math.min(MAX_BPM, Math.max(MIN_BPM, Math.round(value)))
}

export function clampBeats(value: number): number {
  if (!Number.isFinite(value)) return DEFAULT_SETTINGS.beats
  return Math.min(MAX_BEATS, Math.max(MIN_BEATS, Math.round(value)))
}

export function clampVolume(value: number): number {
  if (!Number.isFinite(value)) return DEFAULT_SETTINGS.volume
  return Math.min(1, Math.max(0, value))
}

export function loadSettings(storage: Storage | undefined = defaultStorage()): MetronomeSettings {
  if (!storage) return { ...DEFAULT_SETTINGS }
  try {
    const saved = JSON.parse(storage.getItem(STORAGE_KEY) ?? '{}') as Partial<MetronomeSettings>
    return {
      bpm: clampBpm(saved.bpm ?? DEFAULT_SETTINGS.bpm),
      beats: clampBeats(saved.beats ?? DEFAULT_SETTINGS.beats),
      accent: typeof saved.accent === 'boolean' ? saved.accent : DEFAULT_SETTINGS.accent,
      volume: clampVolume(saved.volume ?? DEFAULT_SETTINGS.volume),
    }
  } catch {
    return { ...DEFAULT_SETTINGS }
  }
}

function defaultStorage(): Storage | undefined {
  try {
    return globalThis.localStorage
  } catch {
    return undefined
  }
}

export function saveSettings(
  settings: Partial<MetronomeSettings>,
  storage: Storage | undefined = defaultStorage(),
): boolean {
  if (!storage) return false
  try {
    const latest = loadSettings(storage)
    storage.setItem(STORAGE_KEY, JSON.stringify({ ...latest, ...settings }))
    return true
  } catch {
    // Private browsing or a full quota: keep the current session working.
    return false
  }
}

/** BPM from tap timestamps in milliseconds, or null until there are two taps. */
export function tapsToBpm(taps: number[]): number | null {
  if (taps.length < 2) return null
  const intervals = taps.slice(1).map((tap, index) => tap - taps[index])
  const average = intervals.reduce((total, interval) => total + interval, 0) / intervals.length
  if (average <= 0) return null
  return clampBpm(60000 / average)
}
