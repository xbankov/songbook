export interface Pitch {
  frequency: number
  clarity: number
}

export interface DetectedNote {
  name: string
  pitchClass: string
  octave: number
  cents: number
  target: number
}

export interface TunerPreset {
  id: string
  label: string
  notes: string[]
}

export const MIN_FREQUENCY = 50
export const MAX_FREQUENCY = 1200
export const DEFAULT_A4 = 440
const YIN_THRESHOLD = 0.2
const MIN_RMS = 0.01
const MIN_CLARITY = 0.5
const MAX_STRING_OFFSET = 100
const TARGET_SAMPLE_RATE = 24000
const NOTE_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
const PITCH_CLASS: Record<string, number> = {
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

export const TUNER_PRESETS: TunerPreset[] = [
  { id: 'chromatic', label: 'Chromatic', notes: [] },
  { id: 'guitar', label: 'Guitar', notes: ['E2', 'A2', 'D3', 'G3', 'B3', 'E4'] },
  { id: 'ukulele', label: 'Ukulele', notes: ['G4', 'C4', 'E4', 'A4'] },
  { id: 'mandolin', label: 'Mandolin', notes: ['G3', 'D4', 'A4', 'E5'] },
  { id: 'banjo', label: 'Banjo', notes: ['G4', 'D3', 'G3', 'B3', 'D4'] },
]

/**
 * A long-enough time window for the lowest note, while keeping the analyser
 * buffer bounded on high-sample-rate devices.
 */
export function analysisWindowSize(sampleRate: number): number {
  const needed = Math.ceil((sampleRate / MIN_FREQUENCY) * 2)
  let size = 2048
  while (size < needed && size < 8192) size *= 2
  return size
}

/**
 * Detect the fundamental with the YIN cumulative-mean normalized difference.
 * The signal is averaged down to roughly 24 kHz first: that keeps the quadratic
 * search cheap and still leaves enough periods for a low guitar string.
 */
export function detectPitch(
  buffer: Float32Array<ArrayBufferLike>,
  sampleRate: number,
): Pitch | null {
  if (!buffer.length || !sampleRate) return null

  const decimation = Math.max(1, Math.round(sampleRate / TARGET_SAMPLE_RATE))
  const effectiveRate = sampleRate / decimation
  const length = Math.floor(buffer.length / decimation)
  if (length < 64) return null

  const centered = new Float32Array(length)
  let mean = 0
  for (let index = 0; index < length; index += 1) {
    let value = 0
    for (let offset = 0; offset < decimation; offset += 1) {
      value += buffer[index * decimation + offset]
    }
    value /= decimation
    centered[index] = value
    mean += value
  }
  mean /= length

  let sumSquares = 0
  for (let index = 0; index < length; index += 1) {
    const value = centered[index] - mean
    centered[index] = value
    sumSquares += value * value
  }
  const rms = Math.sqrt(sumSquares / length)
  if (rms < MIN_RMS) return null

  const maxTau = Math.min(
    Math.floor(length / 2),
    Math.floor(effectiveRate / MIN_FREQUENCY),
  )
  const minTau = Math.max(2, Math.floor(effectiveRate / MAX_FREQUENCY))
  if (maxTau <= minTau) return null

  const yin = new Float32Array(maxTau + 1)
  for (let tau = 1; tau <= maxTau; tau += 1) {
    let difference = 0
    for (let index = 0; index < length - tau; index += 1) {
      const delta = centered[index] - centered[index + tau]
      difference += delta * delta
    }
    yin[tau] = difference
  }

  yin[0] = 1
  let runningSum = 0
  for (let tau = 1; tau <= maxTau; tau += 1) {
    runningSum += yin[tau]
    yin[tau] = (yin[tau] * tau) / (runningSum || 1)
  }

  let tauEstimate = -1
  for (let tau = minTau; tau <= maxTau; tau += 1) {
    if (yin[tau] < YIN_THRESHOLD) {
      while (tau + 1 <= maxTau && yin[tau + 1] < yin[tau]) tau += 1
      tauEstimate = tau
      break
    }
  }
  if (tauEstimate === -1) return null

  const s0 = yin[tauEstimate - 1] ?? yin[tauEstimate]
  const s1 = yin[tauEstimate]
  const s2 = yin[tauEstimate + 1] ?? s1
  const denominator = 2 * (s0 - 2 * s1 + s2)
  const shift = denominator === 0 ? 0 : (s0 - s2) / denominator
  const tau = tauEstimate + Math.max(-1, Math.min(1, shift))
  const frequency = effectiveRate / tau
  const clarity = Math.max(0, Math.min(1, 1 - s1))
  if (
    frequency < MIN_FREQUENCY ||
    frequency > MAX_FREQUENCY ||
    clarity < MIN_CLARITY
  ) {
    return null
  }
  return { frequency, clarity }
}

export function frequencyToNote(frequency: number, a4 = DEFAULT_A4): DetectedNote {
  const midi = 69 + 12 * Math.log2(frequency / a4)
  const rounded = Math.round(midi)
  const target = a4 * 2 ** ((rounded - 69) / 12)
  const cents = 1200 * Math.log2(frequency / target)
  const pitchClass = NOTE_NAMES[((rounded % 12) + 12) % 12]
  const octave = Math.floor(rounded / 12) - 1
  return {
    name: `${pitchClass}${octave}`,
    pitchClass,
    octave,
    cents,
    target,
  }
}

export function noteToFrequency(note: string, a4 = DEFAULT_A4): number {
  const match = note.match(/^([A-G][#b]?)(-?\d+)$/)
  if (!match) return 0
  const pitchClass = PITCH_CLASS[match[1]]
  if (pitchClass === undefined) return 0
  const octave = Number(match[2])
  const midi = (octave + 1) * 12 + pitchClass
  return a4 * 2 ** ((midi - 69) / 12)
}

export function nearestString(
  frequency: number | null,
  notes: string[],
  a4 = DEFAULT_A4,
): string | null {
  if (frequency === null || !notes.length) return null
  let best: string | null = null
  let bestCents = Infinity
  for (const note of notes) {
    const target = noteToFrequency(note, a4)
    if (!target) continue
    const cents = Math.abs(1200 * Math.log2(frequency / target))
    if (cents < bestCents) {
      bestCents = cents
      best = note
    }
  }
  return bestCents <= MAX_STRING_OFFSET ? best : null
}
