/**
 * Guesses a chord name from the notes heard over a stretch of music.
 *
 * Each candidate chord is scored by how much of the sounding time falls on
 * its tones. Small bonuses for a matching bass note and for chords that fit
 * the key decide between candidates that hold the same notes, such as
 * Csus2 and Gsus4.
 */

const SHARP_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
const FLAT_NAMES = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B']

interface ChordTemplate {
  suffix: string
  intervals: readonly number[]
  // Makes a plain triad win over a rarer chord that fits the notes equally.
  penalty: number
}

const TEMPLATES: readonly ChordTemplate[] = [
  { suffix: '', intervals: [0, 4, 7], penalty: 0 },
  { suffix: 'm', intervals: [0, 3, 7], penalty: 0 },
  { suffix: '7', intervals: [0, 4, 7, 10], penalty: 0.02 },
  { suffix: 'maj7', intervals: [0, 4, 7, 11], penalty: 0.02 },
  { suffix: 'm7', intervals: [0, 3, 7, 10], penalty: 0.02 },
  { suffix: 'sus2', intervals: [0, 2, 7], penalty: 0.02 },
  { suffix: 'sus4', intervals: [0, 5, 7], penalty: 0.02 },
  { suffix: 'dim', intervals: [0, 3, 6], penalty: 0.02 },
]

const MAJOR_SCALE = [0, 2, 4, 5, 7, 9, 11]
// Natural minor plus the raised seventh, so the major V chord of a minor
// key (E in A minor) counts as fitting the key.
const MINOR_SCALE = [0, 2, 3, 5, 7, 8, 10, 11]

// A chord tone that never sounds makes the chord less likely than one that
// covers the same notes without the gap.
const MISSING_TONE_PENALTY = 0.15
const BASS_ROOT_BONUS = 0.1
const IN_KEY_BONUS = 0.03

// Below this share of time on chord tones (minus time off them), or this
// lead over the runner-up, the guess is shown as uncertain. So is a chord
// with a tone that never sounds: two notes do not make a chord.
const MIN_FIT = 0.6
const MIN_MARGIN = 0.05

export interface KeyContext {
  tonic: number
  minor: boolean
  preferFlats: boolean
}

export interface ChordGuess {
  name: string
  uncertain: boolean
}

/**
 * The best chord for the given time spent on each pitch class (index 0 is
 * C), or null when nothing sounds. `bass` is the pitch class of the lowest
 * note, if known.
 */
export function matchChord(
  weights: readonly number[],
  bass: number | null,
  key: KeyContext | null,
): ChordGuess | null {
  if (weights.length !== 12 || !weights.every((weight) => Number.isFinite(weight) && weight >= 0)) {
    throw new RangeError('Expected 12 finite, non-negative pitch-class weights.')
  }
  const total = weights.reduce((sum, weight) => sum + weight, 0)
  if (total <= 0) return null

  let best: { name: string; score: number; fit: number; complete: boolean } | null = null
  let runnerUp = -Infinity
  for (let root = 0; root < 12; root++) {
    for (const template of TEMPLATES) {
      const tones = template.intervals.map((interval) => (root + interval) % 12)
      const inside = tones.reduce((sum, tone) => sum + weights[tone], 0)
      const fit = (2 * inside - total) / total
      const missing = tones.filter((tone) => weights[tone] === 0).length
      let score = fit - missing * MISSING_TONE_PENALTY - template.penalty
      if (bass === root) score += BASS_ROOT_BONUS
      if (key && tones.every((tone) => inKey(tone, key))) score += IN_KEY_BONUS

      if (!best || score > best.score) {
        if (best) runnerUp = best.score
        best = { name: chordName(root, template.suffix, key), score, fit, complete: missing === 0 }
      } else if (score > runnerUp) {
        runnerUp = score
      }
    }
  }
  // Cannot happen, because the loops always run.
  if (!best) throw new Error('No chord candidate was scored')
  const winner = best
  return {
    name: winner.name,
    uncertain: !winner.complete || winner.fit < MIN_FIT || winner.score - runnerUp < MIN_MARGIN,
  }
}

function inKey(tone: number, key: KeyContext): boolean {
  const scale = key.minor ? MINOR_SCALE : MAJOR_SCALE
  return scale.includes((tone - key.tonic + 12) % 12)
}

function chordName(root: number, suffix: string, key: KeyContext | null): string {
  const names = key?.preferFlats ? FLAT_NAMES : SHARP_NAMES
  return names[root] + suffix
}
