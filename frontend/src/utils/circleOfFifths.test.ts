import { describe, expect, it } from 'vitest'
import {
  KEY_OPTIONS,
  MAJOR_KEYS,
  MINOR_KEYS,
  formatInterval,
  intervalBetween,
} from './circleOfFifths'

const NOTE_INDEX: Record<string, number> = {
  C: 0,
  'C#': 1,
  Db: 1,
  D: 2,
  'D#': 3,
  Eb: 3,
  E: 4,
  F: 5,
  'F#': 6,
  Gb: 6,
  G: 7,
  'G#': 8,
  Ab: 8,
  A: 9,
  'A#': 10,
  Bb: 10,
  B: 11,
}

function chordNames(name: string, keys = MAJOR_KEYS): string[] {
  const key = keys.find((candidate) => candidate.name === name)
  if (!key) throw new Error(`No key named ${name}`)
  return key.chords.map((chord) => chord.name)
}

describe('circle order', () => {
  it('has twelve major and twelve minor keys', () => {
    expect(MAJOR_KEYS).toHaveLength(12)
    expect(MINOR_KEYS).toHaveLength(12)
  })

  it('puts a fifth between neighbours, all the way round', () => {
    for (const keys of [MAJOR_KEYS, MINOR_KEYS]) {
      keys.forEach((key, index) => {
        const next = keys[(index + 1) % keys.length]
        expect((NOTE_INDEX[next.root] - NOTE_INDEX[key.root] + 12) % 12).toBe(7)
      })
    }
  })

  it('pairs each major key with its relative minor', () => {
    MAJOR_KEYS.forEach((major, index) => {
      const minor = MINOR_KEYS[index]
      expect(major.relative).toBe(minor.name)
      expect(minor.relative).toBe(major.name)
      expect((NOTE_INDEX[major.root] - NOTE_INDEX[minor.root] + 12) % 12).toBe(3)
      expect(minor.signature).toBe(major.signature)
    })
  })

  it('labels key signatures', () => {
    expect(MAJOR_KEYS[0].signature).toBe('No sharps or flats')
    expect(MAJOR_KEYS[1].signature).toBe('1 sharp')
    expect(MAJOR_KEYS[6].signature).toBe('6 sharps')
    expect(MAJOR_KEYS[7].signature).toBe('5 flats')
    expect(MAJOR_KEYS[11].signature).toBe('1 flat')
  })

  it('gives every key a unique id', () => {
    const ids = [...MAJOR_KEYS, ...MINOR_KEYS].map((key) => key.id)
    expect(new Set(ids).size).toBe(ids.length)
  })

  it('shows both spellings for the enharmonic keys', () => {
    expect(MAJOR_KEYS.find((key) => key.name === 'F#')?.display).toBe('F#/Gb')
    expect(MINOR_KEYS.find((key) => key.name === 'D#m')?.display).toBe('D#m/Ebm')
    expect(MAJOR_KEYS[0].display).toBe('C')
  })
})

describe('diatonic chords', () => {
  it('builds the chords of C major with roman numerals', () => {
    expect(MAJOR_KEYS[0].chords).toEqual([
      { roman: 'I', name: 'C' },
      { roman: 'ii', name: 'Dm' },
      { roman: 'iii', name: 'Em' },
      { roman: 'IV', name: 'F' },
      { roman: 'V', name: 'G' },
      { roman: 'vi', name: 'Am' },
      { roman: 'vii°', name: 'Bdim' },
    ])
  })

  it('builds the chords of A minor', () => {
    expect(chordNames('Am', MINOR_KEYS)).toEqual(['Am', 'Bdim', 'C', 'Dm', 'Em', 'F', 'G'])
    expect(MINOR_KEYS[0].chords.map((chord) => chord.roman)).toEqual([
      'i',
      'ii°',
      'III',
      'iv',
      'v',
      'VI',
      'VII',
    ])
  })

  it('spells each scale with one of every letter', () => {
    for (const key of [...MAJOR_KEYS, ...MINOR_KEYS]) {
      const letters = key.chords.map((chord) => chord.name[0])
      expect(new Set(letters).size).toBe(7)
    }
  })

  it('uses the right accidentals in sharp and flat keys', () => {
    expect(chordNames('F#')).toEqual(['F#', 'G#m', 'A#m', 'B', 'C#', 'D#m', 'E#dim'])
    expect(chordNames('Db')).toEqual(['Db', 'Ebm', 'Fm', 'Gb', 'Ab', 'Bbm', 'Cdim'])
    expect(chordNames('G#m', MINOR_KEYS)).toEqual(['G#m', 'A#dim', 'B', 'C#m', 'D#m', 'E', 'F#'])
  })
})

describe('KEY_OPTIONS', () => {
  it('lists the twelve pitch classes once each', () => {
    expect(KEY_OPTIONS).toHaveLength(12)
    expect(new Set(KEY_OPTIONS.map((option) => NOTE_INDEX[option.value])).size).toBe(12)
  })
})

describe('formatInterval', () => {
  it('signs non-zero intervals', () => {
    expect(formatInterval(0)).toBe('0')
    expect(formatInterval(5)).toBe('+5')
    expect(formatInterval(-3)).toBe('-3')
  })
})

describe('intervalBetween', () => {
  it('measures up, down and the shortest way', () => {
    expect(intervalBetween('C', 'G')).toEqual({ shortest: -5, up: 7, down: -5 })
    expect(intervalBetween('C', 'D')).toEqual({ shortest: 2, up: 2, down: -10 })
    expect(intervalBetween('C', 'F#')).toEqual({ shortest: 6, up: 6, down: -6 })
  })

  it('is zero between the same root', () => {
    expect(intervalBetween('A', 'A')).toEqual({ shortest: 0, up: 0, down: 0 })
  })

  it('treats enharmonic roots as the same pitch', () => {
    expect(intervalBetween('C#', 'Db')).toEqual({ shortest: 0, up: 0, down: 0 })
    expect(intervalBetween('Bb', 'A#')).toEqual({ shortest: 0, up: 0, down: 0 })
  })
})
