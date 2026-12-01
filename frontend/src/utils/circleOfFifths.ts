export type KeyMode = 'major' | 'minor'

export interface DiatonicChord {
  roman: string
  name: string
}

export interface KeyInfo {
  id: string
  name: string
  display: string
  root: string
  mode: KeyMode
  relative: string
  signature: string
  chords: DiatonicChord[]
}

const LETTERS = ['C', 'D', 'E', 'F', 'G', 'A', 'B']
const NATURAL_PITCH: Record<string, number> = {
  C: 0,
  D: 2,
  E: 4,
  F: 5,
  G: 7,
  A: 9,
  B: 11,
}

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

const MAJOR_ROOTS = ['C', 'G', 'D', 'A', 'E', 'B', 'F#', 'Db', 'Ab', 'Eb', 'Bb', 'F']
const MINOR_ROOTS = ['A', 'E', 'B', 'F#', 'C#', 'G#', 'D#', 'Bb', 'F', 'C', 'G', 'D']
const SIGNATURES = [0, 1, 2, 3, 4, 5, 6, -5, -4, -3, -2, -1]

const MAJOR_SCALE = [0, 2, 4, 5, 7, 9, 11]
const MINOR_SCALE = [0, 2, 3, 5, 7, 8, 10]
const MAJOR_QUALITIES = ['', 'm', 'm', '', '', 'm', 'dim']
const MINOR_QUALITIES = ['m', 'dim', '', 'm', 'm', '', '']
const MAJOR_ROMANS = ['I', 'ii', 'iii', 'IV', 'V', 'vi', 'vii°']
const MINOR_ROMANS = ['i', 'ii°', 'III', 'iv', 'v', 'VI', 'VII']

export const KEY_OPTIONS = [
  { value: 'C', label: 'C' },
  { value: 'C#', label: 'C#/Db' },
  { value: 'D', label: 'D' },
  { value: 'D#', label: 'D#/Eb' },
  { value: 'E', label: 'E' },
  { value: 'F', label: 'F' },
  { value: 'F#', label: 'F#/Gb' },
  { value: 'G', label: 'G' },
  { value: 'G#', label: 'G#/Ab' },
  { value: 'A', label: 'A' },
  { value: 'A#', label: 'A#/Bb' },
  { value: 'B', label: 'B' },
]

function signatureLabel(value: number): string {
  if (value === 0) return 'No sharps or flats'
  const count = Math.abs(value)
  return `${count} ${value > 0 ? 'sharp' : 'flat'}${count === 1 ? '' : 's'}`
}

function spellNote(root: string, offset: number, degree: number): string {
  const rootLetterIndex = LETTERS.indexOf(root[0])
  const letter = LETTERS[(rootLetterIndex + degree) % 7]
  const target = (NOTE_INDEX[root] + offset) % 12
  const difference = (target - NATURAL_PITCH[letter] + 12) % 12
  const accidental =
    difference === 1
      ? '#'
      : difference === 2
        ? '##'
        : difference === 11
          ? 'b'
          : difference === 10
            ? 'bb'
            : ''
  return `${letter}${accidental}`
}

function buildKey(
  root: string,
  mode: KeyMode,
  index: number,
  signature: number,
  relativeRoot: string,
  relativeMode: KeyMode,
): KeyInfo {
  const scale = mode === 'major' ? MAJOR_SCALE : MINOR_SCALE
  const qualities = mode === 'major' ? MAJOR_QUALITIES : MINOR_QUALITIES
  const romans = mode === 'major' ? MAJOR_ROMANS : MINOR_ROMANS
  const name = mode === 'major' ? root : `${root}m`
  const relative = relativeMode === 'major' ? relativeRoot : `${relativeRoot}m`
  const display = name === 'F#' ? 'F#/Gb' : name === 'D#m' ? 'D#m/Ebm' : name
  return {
    id: `${mode}-${index}`,
    name,
    display,
    root,
    mode,
    relative,
    signature: signatureLabel(signature),
    chords: scale.map((offset, chordIndex) => ({
      roman: romans[chordIndex],
      name: `${spellNote(root, offset, chordIndex)}${qualities[chordIndex]}`,
    })),
  }
}

export const MAJOR_KEYS: KeyInfo[] = MAJOR_ROOTS.map((root, index) =>
  buildKey(root, 'major', index, SIGNATURES[index], MINOR_ROOTS[index], 'minor'),
)

export const MINOR_KEYS: KeyInfo[] = MINOR_ROOTS.map((root, index) =>
  buildKey(root, 'minor', index, SIGNATURES[index], MAJOR_ROOTS[index], 'major'),
)

export function formatInterval(value: number): string {
  if (value === 0) return '0'
  return value > 0 ? `+${value}` : `${value}`
}

export function intervalBetween(fromRoot: string, toRoot: string) {
  const diff = (NOTE_INDEX[toRoot] - NOTE_INDEX[fromRoot] + 12) % 12
  return {
    shortest: diff > 6 ? diff - 12 : diff,
    up: diff,
    down: diff === 0 ? 0 : diff - 12,
  }
}
