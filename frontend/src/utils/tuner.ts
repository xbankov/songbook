export const NOTE_NAMES = [
  'C',
  'C#',
  'D',
  'D#',
  'E',
  'F',
  'F#',
  'G',
  'G#',
  'A',
  'A#',
  'B',
] as const

export interface PitchReading {
  frequency: number
  name: string
  octave: number
  cents: number
  targetFrequency: number
}

export interface TunerPreset {
  id: string
  name: string
  notes: string[]
}

export const TUNER_PRESETS: TunerPreset[] = [
  { id: 'chromatic', name: 'Chromatic', notes: [] },
  { id: 'guitar', name: 'Guitar', notes: ['E2', 'A2', 'D3', 'G3', 'B3', 'E4'] },
  { id: 'ukulele', name: 'Ukulele', notes: ['G4', 'C4', 'E4', 'A4'] },
  { id: 'mandolin', name: 'Mandolin', notes: ['G3', 'D4', 'A4', 'E5'] },
  { id: 'banjo', name: 'Banjo', notes: ['G4', 'D3', 'G3', 'B3', 'D4'] },
]

export function clampA4(value: number): number {
  if (!Number.isFinite(value)) return 440
  return Math.min(450, Math.max(430, Math.round(value)))
}

/**
 * YIN pitch detector for a monophonic instrument.
 * Returns null for silence or a pitch outside the supported 60–1000 Hz range.
 */
export function detectPitch(
  buffer: Float32Array,
  sampleRate: number,
): number | null {
  const size = buffer.length
  if (size < 32 || !Number.isFinite(sampleRate) || sampleRate <= 0) return null

  let mean = 0
  for (let index = 0; index < size; index += 1) mean += buffer[index]
  mean /= size

  let energy = 0
  for (let index = 0; index < size; index += 1) {
    const value = buffer[index] - mean
    energy += value * value
  }
  if (Math.sqrt(energy / size) < 0.01) return null

  const minLag = Math.max(2, Math.floor(sampleRate / 1000))
  const maxLag = Math.min(Math.floor(sampleRate / 60), Math.floor(size / 2))
  if (maxLag <= minLag) return null

  const difference = new Float32Array(maxLag + 1)
  for (let lag = 1; lag <= maxLag; lag += 1) {
    let total = 0
    for (let index = 0; index < size - lag; index += 1) {
      const delta = buffer[index] - mean - (buffer[index + lag] - mean)
      total += delta * delta
    }
    difference[lag] = total
  }

  const cumulative = new Float32Array(maxLag + 1)
  cumulative[0] = 1
  let running = 0
  for (let lag = 1; lag <= maxLag; lag += 1) {
    running += difference[lag]
    cumulative[lag] = running === 0 ? 1 : (difference[lag] * lag) / running
  }

  let lag = minLag
  while (lag <= maxLag) {
    if (cumulative[lag] < 0.15) {
      while (lag + 1 <= maxLag && cumulative[lag + 1] < cumulative[lag]) {
        lag += 1
      }
      break
    }
    lag += 1
  }
  if (lag > maxLag) return null

  const left = cumulative[lag - 1]
  const centre = cumulative[lag]
  const right = cumulative[lag + 1] ?? centre
  const denominator = 2 * (2 * centre - left - right)
  const shift = denominator === 0 ? 0 : (right - left) / denominator
  const frequency = sampleRate / (lag + shift)

  if (!Number.isFinite(frequency) || frequency < 60 || frequency > 1000) {
    return null
  }
  return frequency
}

export function frequencyToReading(
  frequency: number,
  a4 = 440,
): PitchReading {
  const midi = 69 + 12 * Math.log2(frequency / a4)
  const nearest = Math.round(midi)
  const cents = Math.round((midi - nearest) * 100)
  const name = NOTE_NAMES[((nearest % 12) + 12) % 12]
  const octave = Math.floor(nearest / 12) - 1
  const targetFrequency = a4 * 2 ** ((nearest - 69) / 12)
  return { frequency, name, octave, cents, targetFrequency }
}

export function noteName(reading: PitchReading): string {
  return `${reading.name}${reading.octave}`
}

export function formatCents(cents: number): string {
  if (cents === 0) return '0¢'
  return `${cents > 0 ? '+' : ''}${cents}¢`
}
