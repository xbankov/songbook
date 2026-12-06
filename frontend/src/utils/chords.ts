const chromatic = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']

export function transposeChord(chord: string, semitones: number): string {
  if (semitones === 0) return chord
  const match = chord.match(/^([A-G][#b]?)(.*)$/)
  if (!match) return chord
  let idx = chromatic.indexOf(match[1])
  if (idx === -1) return chord
  idx = (idx + semitones + 12) % 12
  return chromatic[idx] + (match[2] || '')
}

/**
 * Semitones to move a song's chords so they show the shapes for `capo`.
 *
 * The song's chords are shapes for its own capo. A higher capo needs lower
 * shapes to sound the same, so the shift is the song's capo minus the new
 * one. `null` keeps the song's capo and its shapes.
 */
export function capoShapeShift(songCapo: number, capo: number | null): number {
  return capo === null ? 0 : songCapo - capo
}

export type ChordDiagramMode = 'none' | 'uncommon' | 'all'
