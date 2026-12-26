import { describe, expect, it } from 'vitest'
import {
  DEFAULT_A4,
  MAX_FREQUENCY,
  MIN_FREQUENCY,
  TUNER_PRESETS,
  analysisWindowSize,
  detectPitch,
  frequencyToNote,
  nearestString,
  noteToFrequency,
} from './tuner'

function sine(
  frequency: number,
  sampleRate: number,
  size = analysisWindowSize(sampleRate),
  amplitude = 0.5,
) {
  const buffer = new Float32Array(size)
  for (let index = 0; index < size; index += 1) {
    buffer[index] = amplitude * Math.sin((2 * Math.PI * frequency * index) / sampleRate)
  }
  return buffer
}

function cents(actual: number, expected: number): number {
  return 1200 * Math.log2(actual / expected)
}

/** Repeatable white noise, so a failure can be reproduced. */
function noise(size: number, seed = 1): Float32Array {
  const buffer = new Float32Array(size)
  let state = seed
  for (let index = 0; index < size; index += 1) {
    state = (state * 1664525 + 1013904223) % 2 ** 32
    buffer[index] = state / 2 ** 31 - 1
  }
  return buffer
}

function found<T>(value: T | null | undefined): T {
  if (value === null || value === undefined) throw new Error('Expected a value')
  return value
}

const GUITAR_STRINGS = found(TUNER_PRESETS.find((preset) => preset.id === 'guitar')).notes

describe('analysisWindowSize', () => {
  it('holds two periods of the lowest note, as a power of two', () => {
    for (const rate of [22050, 44100, 48000]) {
      const size = analysisWindowSize(rate)
      expect(Math.log2(size) % 1).toBe(0)
      expect(size).toBeGreaterThanOrEqual((rate / MIN_FREQUENCY) * 2)
    }
  })

  it('stays between 2048 and 8192 samples', () => {
    expect(analysisWindowSize(8000)).toBe(2048)
    expect(analysisWindowSize(192000)).toBe(8192)
  })
})

describe('detectPitch', () => {
  it.each([44100, 48000])('finds A4 within one cent at %i Hz', (rate) => {
    const pitch = detectPitch(sine(440, rate), rate)
    expect(pitch).not.toBeNull()
    expect(Math.abs(cents(found(pitch).frequency, 440))).toBeLessThan(1)
    expect(found(pitch).clarity).toBeGreaterThan(0.9)
  })

  it.each(GUITAR_STRINGS)('finds guitar string %s within one cent', (note) => {
    const target = noteToFrequency(note)
    const pitch = detectPitch(sine(target, 48000), 48000)
    expect(pitch).not.toBeNull()
    expect(Math.abs(cents(found(pitch).frequency, target))).toBeLessThan(1)
  })

  it('finds the fundamental under a strong second harmonic', () => {
    const rate = 44100
    const fundamental = sine(110, rate)
    const harmonic = sine(220, rate, fundamental.length, 0.4)
    const mixed = fundamental.map((value, index) => value + harmonic[index])
    const pitch = detectPitch(mixed, rate)
    expect(pitch).not.toBeNull()
    expect(Math.abs(cents(found(pitch).frequency, 110))).toBeLessThan(1)
  })

  it('ignores silence and very quiet input', () => {
    expect(detectPitch(new Float32Array(4096), 44100)).toBeNull()
    expect(detectPitch(sine(440, 44100, 4096, 0.005), 44100)).toBeNull()
  })

  it('ignores a constant offset with no tone', () => {
    expect(detectPitch(new Float32Array(4096).fill(0.5), 44100)).toBeNull()
  })

  it('ignores noise', () => {
    expect(detectPitch(noise(4096), 44100)).toBeNull()
  })

  it('ignores tones outside the tuner range', () => {
    expect(detectPitch(sine(MIN_FREQUENCY / 2, 48000), 48000)).toBeNull()
    expect(detectPitch(sine(MAX_FREQUENCY * 2, 48000), 48000)).toBeNull()
  })

  it('rejects empty or unusable input', () => {
    expect(detectPitch(new Float32Array(0), 44100)).toBeNull()
    expect(detectPitch(sine(440, 44100, 4096), 0)).toBeNull()
    expect(detectPitch(sine(440, 44100, 32), 44100)).toBeNull()
  })
})

describe('frequencyToNote', () => {
  it('names an exact note with zero cents', () => {
    const note = frequencyToNote(440)
    expect(note).toMatchObject({ name: 'A4', pitchClass: 'A', octave: 4, target: 440 })
    expect(note.cents).toBeCloseTo(0, 6)
  })

  it('reports how far off the nearest note a frequency is', () => {
    const sharp = frequencyToNote(440 * 2 ** (10 / 1200))
    expect(sharp.name).toBe('A4')
    expect(sharp.cents).toBeCloseTo(10, 6)

    const flat = frequencyToNote(440 * 2 ** (-30 / 1200))
    expect(flat.name).toBe('A4')
    expect(flat.cents).toBeCloseTo(-30, 6)
  })

  it('rounds to the nearer note past the half-way point', () => {
    expect(frequencyToNote(440 * 2 ** (60 / 1200)).name).toBe('A#4')
  })

  it('changes octave at C', () => {
    expect(frequencyToNote(noteToFrequency('B3')).name).toBe('B3')
    expect(frequencyToNote(noteToFrequency('C4')).name).toBe('C4')
    expect(frequencyToNote(noteToFrequency('E2')).name).toBe('E2')
  })

  it('follows a custom A4 reference', () => {
    const note = frequencyToNote(432, 432)
    expect(note.name).toBe('A4')
    expect(note.cents).toBeCloseTo(0, 6)
    expect(frequencyToNote(440, 432).cents).toBeCloseTo(cents(440, 432), 6)
  })
})

describe('noteToFrequency', () => {
  it('converts note names to frequencies', () => {
    expect(noteToFrequency('A4')).toBe(DEFAULT_A4)
    expect(noteToFrequency('A3')).toBeCloseTo(220, 6)
    expect(noteToFrequency('C4')).toBeCloseTo(261.6256, 3)
    expect(noteToFrequency('E2')).toBeCloseTo(82.4069, 3)
  })

  it('treats sharps and flats as the same pitch', () => {
    expect(noteToFrequency('C#4')).toBeCloseTo(noteToFrequency('Db4'), 9)
    expect(noteToFrequency('A#3')).toBeCloseTo(noteToFrequency('Bb3'), 9)
  })

  it('follows a custom A4 reference', () => {
    expect(noteToFrequency('A4', 432)).toBe(432)
  })

  it('returns 0 for names it cannot read', () => {
    expect(noteToFrequency('')).toBe(0)
    expect(noteToFrequency('A')).toBe(0)
    expect(noteToFrequency('H2')).toBe(0)
    expect(noteToFrequency('Fb4')).toBe(0)
  })
})

describe('nearestString', () => {
  const guitar = GUITAR_STRINGS

  it('picks the closest string', () => {
    expect(nearestString(84, guitar)).toBe('E2')
    expect(nearestString(108, guitar)).toBe('A2')
    expect(nearestString(330, guitar)).toBe('E4')
  })

  it('returns null more than a semitone from every string', () => {
    expect(nearestString(160, guitar)).toBeNull()
  })

  it('returns null without a pitch or without strings', () => {
    expect(nearestString(null, guitar)).toBeNull()
    expect(nearestString(440, [])).toBeNull()
  })

  it('skips string names it cannot read', () => {
    expect(nearestString(440, ['bad', 'A4'])).toBe('A4')
  })
})

describe('TUNER_PRESETS', () => {
  it('only holds note names the tuner can read', () => {
    for (const preset of TUNER_PRESETS) {
      for (const note of preset.notes) {
        expect(noteToFrequency(note)).toBeGreaterThan(0)
      }
    }
  })
})
