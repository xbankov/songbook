import { describe, expect, it } from 'vitest'
import { capoShapeShift, transposeChord } from './chords'

describe('transposeChord', () => {
  it('returns the chord unchanged for zero semitones', () => {
    expect(transposeChord('Bbmaj7', 0)).toBe('Bbmaj7')
  })

  it('transposes up and keeps the chord quality', () => {
    expect(transposeChord('C', 2)).toBe('D')
    expect(transposeChord('Am7', 3)).toBe('Cm7')
    expect(transposeChord('F#sus4', 1)).toBe('Gsus4')
  })

  it('transposes down and wraps around the octave', () => {
    expect(transposeChord('C', -1)).toBe('B')
    expect(transposeChord('A', -9)).toBe('C')
    expect(transposeChord('B', 1)).toBe('C')
  })

  it('spells every result with sharps', () => {
    expect(transposeChord('C', 1)).toBe('C#')
    expect(transposeChord('G', -1)).toBe('F#')
  })

  it('leaves chords it cannot read unchanged', () => {
    expect(transposeChord('N.C.', 2)).toBe('N.C.')
    expect(transposeChord('', 2)).toBe('')
    expect(transposeChord('H7', 2)).toBe('H7')
  })
})

describe('capoShapeShift', () => {
  it('shows G shapes for a song in A played with capo 2', () => {
    const shift = capoShapeShift(0, 2)
    expect(shift).toBe(-2)
    expect(['A', 'E', 'F#m', 'D'].map((c) => transposeChord(c, shift))).toEqual([
      'G',
      'D',
      'Em',
      'C',
    ])
  })

  it('is relative to the song capo', () => {
    expect(capoShapeShift(2, 0)).toBe(2)
    expect(capoShapeShift(2, 5)).toBe(-3)
    expect(capoShapeShift(3, 3)).toBe(0)
  })

  it('keeps the song shapes when the entry has no capo of its own', () => {
    expect(capoShapeShift(4, null)).toBe(0)
  })
})
