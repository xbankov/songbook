import { describe, expect, it } from 'vitest'
import { transposeChord } from './chords'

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
