import { describe, expect, it } from 'vitest'
import {
  DEFAULT_SETTINGS,
  MAX_BEATS,
  MAX_BPM,
  MIN_BEATS,
  MIN_BPM,
  STORAGE_KEY,
  clampBeats,
  clampBpm,
  clampVolume,
  loadSettings,
  saveSettings,
  tapsToBpm,
} from './metronome'

class MemoryStorage implements Storage {
  private items = new Map<string, string>()

  get length(): number {
    return this.items.size
  }

  clear(): void {
    this.items.clear()
  }

  getItem(key: string): string | null {
    return this.items.get(key) ?? null
  }

  key(index: number): string | null {
    return [...this.items.keys()][index] ?? null
  }

  removeItem(key: string): void {
    this.items.delete(key)
  }

  setItem(key: string, value: string): void {
    this.items.set(key, value)
  }
}

class FullStorage extends MemoryStorage {
  setItem(): void {
    throw new DOMException('Quota exceeded', 'QuotaExceededError')
  }
}

describe('clamping', () => {
  it('keeps the BPM in range and rounds it', () => {
    expect(clampBpm(120.4)).toBe(120)
    expect(clampBpm(1)).toBe(MIN_BPM)
    expect(clampBpm(1000)).toBe(MAX_BPM)
  })

  it('keeps the beats per bar in range and rounds them', () => {
    expect(clampBeats(3.6)).toBe(4)
    expect(clampBeats(0)).toBe(MIN_BEATS)
    expect(clampBeats(12)).toBe(MAX_BEATS)
  })

  it('keeps the volume between 0 and 1 without rounding', () => {
    expect(clampVolume(0.35)).toBe(0.35)
    expect(clampVolume(-1)).toBe(0)
    expect(clampVolume(2)).toBe(1)
  })

  it('uses the defaults for values that are not finite numbers', () => {
    expect(clampBpm(Number.NaN)).toBe(DEFAULT_SETTINGS.bpm)
    expect(clampBeats(Number.POSITIVE_INFINITY)).toBe(DEFAULT_SETTINGS.beats)
    expect(clampVolume(Number.NaN)).toBe(DEFAULT_SETTINGS.volume)
  })
})

describe('loadSettings', () => {
  it('returns the defaults when nothing is saved', () => {
    expect(loadSettings(new MemoryStorage())).toEqual(DEFAULT_SETTINGS)
  })

  it('returns the defaults when there is no storage', () => {
    expect(loadSettings(undefined)).toEqual(DEFAULT_SETTINGS)
  })

  it('returns the defaults when the saved value is not JSON', () => {
    const storage = new MemoryStorage()
    storage.setItem(STORAGE_KEY, '{broken')
    expect(loadSettings(storage)).toEqual(DEFAULT_SETTINGS)
  })

  it('clamps saved values and ignores fields of the wrong type', () => {
    const storage = new MemoryStorage()
    storage.setItem(STORAGE_KEY, JSON.stringify({ bpm: 999, beats: 1, accent: 'yes', volume: 5 }))
    expect(loadSettings(storage)).toEqual({
      bpm: MAX_BPM,
      beats: MIN_BEATS,
      accent: DEFAULT_SETTINGS.accent,
      volume: 1,
    })
  })

  it('returns a copy, so callers cannot change the defaults', () => {
    const settings = loadSettings(undefined)
    settings.bpm = 200
    expect(DEFAULT_SETTINGS.bpm).toBe(100)
  })
})

describe('saveSettings', () => {
  it('merges a partial update into the saved settings', () => {
    const storage = new MemoryStorage()
    expect(saveSettings({ bpm: 140 }, storage)).toBe(true)
    expect(saveSettings({ accent: false }, storage)).toBe(true)
    expect(loadSettings(storage)).toEqual({ ...DEFAULT_SETTINGS, bpm: 140, accent: false })
  })

  it('reports failure when there is no storage', () => {
    expect(saveSettings({ bpm: 140 }, undefined)).toBe(false)
  })

  it('reports failure when the storage refuses the write', () => {
    expect(saveSettings({ bpm: 140 }, new FullStorage())).toBe(false)
  })
})

describe('tapsToBpm', () => {
  it('needs at least two taps', () => {
    expect(tapsToBpm([])).toBeNull()
    expect(tapsToBpm([1000])).toBeNull()
  })

  it('averages the intervals between taps', () => {
    expect(tapsToBpm([0, 500, 1000, 1500])).toBe(120)
    expect(tapsToBpm([0, 400, 1000])).toBe(120)
  })

  it('clamps the result to the BPM range', () => {
    expect(tapsToBpm([0, 10])).toBe(MAX_BPM)
    expect(tapsToBpm([0, 10000])).toBe(MIN_BPM)
  })

  it('ignores taps that do not move forward in time', () => {
    expect(tapsToBpm([1000, 1000])).toBeNull()
    expect(tapsToBpm([1000, 500])).toBeNull()
  })
})
