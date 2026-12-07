import { describe, expect, it } from 'vitest'

import { type KeyContext, matchChord } from './chordInference'

const PITCH = { C: 0, D: 2, Eb: 3, E: 4, F: 5, Gb: 6, G: 7, A: 9, Bb: 10, B: 11 } as const
type Pitch = keyof typeof PITCH

const C_MAJOR: KeyContext = { tonic: 0, minor: false, preferFlats: false }
const A_MINOR: KeyContext = { tonic: 9, minor: true, preferFlats: false }
const F_MAJOR: KeyContext = { tonic: 5, minor: false, preferFlats: true }

function weights(notes: Partial<Record<Pitch, number>>): number[] {
  const result = new Array(12).fill(0)
  for (const [name, weight] of Object.entries(notes)) result[PITCH[name as Pitch]] = weight
  return result
}

describe('matchChord', () => {
  it.each([
    ['C', { C: 1, E: 1, G: 1 }, 'C'],
    ['Am', { A: 1, C: 1, E: 1 }, 'A'],
    ['G7', { G: 1, B: 1, D: 1, F: 1 }, 'G'],
    ['Cmaj7', { C: 1, E: 1, G: 1, B: 1 }, 'C'],
    ['Dm7', { D: 1, F: 1, A: 1, C: 1 }, 'D'],
    ['Dsus4', { D: 1, G: 1, A: 1 }, 'D'],
    ['Dsus2', { D: 1, E: 1, A: 1 }, 'D'],
    ['Bdim', { B: 1, D: 1, F: 1 }, 'B'],
  ] as const)('names %s from its tones and bass', (name, notes, bass) => {
    expect(matchChord(weights(notes), PITCH[bass], C_MAJOR)).toEqual({ name, uncertain: false })
  })

  it('weights notes by duration, so a short passing tone does not change the chord', () => {
    expect(matchChord(weights({ C: 4, E: 4, G: 4, D: 1 }), PITCH.C, C_MAJOR)).toEqual({
      name: 'C',
      uncertain: false,
    })
  })

  it('uses the bass note to tell apart chords with the same notes', () => {
    const notes = weights({ C: 1, D: 1, G: 1 })
    expect(matchChord(notes, PITCH.C, C_MAJOR)?.name).toBe('Csus2')
    expect(matchChord(notes, PITCH.G, C_MAJOR)?.name).toBe('Gsus4')
  })

  it('uses the key to break a tie between major and minor', () => {
    // A power chord has no third.
    const fifth = weights({ E: 1, B: 1 })
    expect(matchChord(fifth, PITCH.E, C_MAJOR)?.name).toBe('Em')
    expect(matchChord(fifth, PITCH.E, { tonic: 4, minor: false, preferFlats: false })?.name).toBe(
      'E',
    )
  })

  it('counts the major dominant of a minor key as fitting the key', () => {
    const fifth = weights({ E: 1, B: 1 })
    expect(matchChord(fifth, PITCH.E, A_MINOR)?.name).toBe('E')
  })

  it('marks a chord without a third as uncertain', () => {
    expect(matchChord(weights({ E: 1, B: 1 }), PITCH.E, C_MAJOR)?.uncertain).toBe(true)
  })

  it('marks a chord with a missing tone as uncertain', () => {
    expect(matchChord(weights({ G: 1, B: 1 }), PITCH.G, C_MAJOR)).toEqual({
      name: 'G',
      uncertain: true,
    })
  })

  it('marks notes that fit no chord well as uncertain', () => {
    expect(matchChord(weights({ C: 1, D: 1, E: 1, F: 1, G: 1 }), PITCH.C, C_MAJOR)).toMatchObject({
      uncertain: true,
    })
  })

  it('spells roots with flats in a flat key', () => {
    expect(matchChord(weights({ Bb: 1, D: 1, F: 1 }), PITCH.Bb, F_MAJOR)?.name).toBe('Bb')
    expect(matchChord(weights({ Bb: 1, D: 1, F: 1 }), PITCH.Bb, C_MAJOR)?.name).toBe('A#')
  })

  it('works without a key or a bass note', () => {
    expect(matchChord(weights({ Eb: 1, Gb: 1, Bb: 1 }), null, null)).toEqual({
      name: 'D#m',
      uncertain: false,
    })
  })

  it('returns null when nothing sounds', () => {
    expect(matchChord(new Array(12).fill(0), null, C_MAJOR)).toBeNull()
  })

  it.each([[[1, 2, 3]], [[...new Array(11).fill(0), -1]], [[...new Array(11).fill(0), NaN]]])(
    'rejects malformed weights %j',
    (bad) => {
      expect(() => matchChord(bad, null, null)).toThrow(RangeError)
    },
  )
})
