import { onBeforeUnmount, ref } from 'vue'
import { DEFAULT_A4, detectPitch, frequencyToNote } from '../utils/tuner'

export type TunerStatus =
  | 'idle'
  | 'requesting'
  | 'listening'
  | 'denied'
  | 'unsupported'
  | 'error'

const ANALYSIS_MS = 50
const SIGNAL_TIMEOUT_MS = 800

type AudioContextConstructor = typeof AudioContext

function audioContextConstructor(): AudioContextConstructor | null {
  if (typeof window === 'undefined') return null
  const windowWithWebkit = window as typeof window & {
    webkitAudioContext?: AudioContextConstructor
  }
  return window.AudioContext ?? windowWithWebkit.webkitAudioContext ?? null
}

function supportAvailable(): boolean {
  return (
    typeof navigator !== 'undefined' &&
    Boolean(navigator.mediaDevices?.getUserMedia) &&
    audioContextConstructor() !== null
  )
}

function permissionDenied(error: unknown): boolean {
  const name = (error as { name?: string } | null)?.name
  return name === 'NotAllowedError' || name === 'SecurityError'
}

export function useTuner() {
  const status = ref<TunerStatus>('idle')
  const error = ref('')
  const frequency = ref<number | null>(null)
  const note = ref('')
  const cents = ref<number | null>(null)
  const clarity = ref(0)
  const hasSignal = ref(false)
  const a4 = ref(DEFAULT_A4)
  const isSupported = ref(supportAvailable())

  let stream: MediaStream | null = null
  let context: AudioContext | null = null
  let source: MediaStreamAudioSourceNode | null = null
  let analyser: AnalyserNode | null = null
  let buffer: Float32Array<ArrayBuffer> | null = null
  let frame: number | null = null
  let lastAnalysis = 0
  let lastSignal = 0
  let recent: number[] = []
  let startToken = 0

  function setA4(value: number) {
    const next = Number.isFinite(value)
      ? Math.min(450, Math.max(430, Math.round(value * 2) / 2))
      : DEFAULT_A4
    a4.value = next
    if (frequency.value !== null) updateNote(frequency.value)
  }

  function updateNote(value: number) {
    const detected = frequencyToNote(value, a4.value)
    frequency.value = value
    note.value = detected.name
    cents.value = detected.cents
  }

  function smooth(value: number): number {
    recent.push(value)
    if (recent.length > 3) recent.shift()
    const sorted = [...recent].sort((left, right) => left - right)
    return sorted[Math.floor(sorted.length / 2)]
  }

  function loop() {
    frame = null
    if (status.value !== 'listening' || !analyser || !context || !buffer) return
    const now = performance.now()
    if (now - lastAnalysis >= ANALYSIS_MS) {
      lastAnalysis = now
      try {
        analyser.getFloatTimeDomainData(buffer)
        const pitch = detectPitch(buffer, context.sampleRate)
        if (pitch) {
          lastSignal = now
          hasSignal.value = true
          clarity.value = pitch.clarity
          updateNote(smooth(pitch.frequency))
        } else if (now - lastSignal > SIGNAL_TIMEOUT_MS) {
          hasSignal.value = false
          frequency.value = null
          note.value = ''
          cents.value = null
          clarity.value = 0
          recent = []
        }
      } catch {
        error.value = 'The microphone stopped responding. Press Start again.'
        stop()
        status.value = 'error'
        return
      }
    }
    frame = requestAnimationFrame(loop)
  }

  async function start() {
    if (status.value === 'requesting' || status.value === 'listening') return
    error.value = ''
    if (!supportAvailable()) {
      isSupported.value = false
      status.value = 'unsupported'
      return
    }
    status.value = 'requesting'
    const token = ++startToken
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: false,
          noiseSuppression: false,
          autoGainControl: false,
        },
      })
    } catch (err) {
      status.value = permissionDenied(err) ? 'denied' : 'error'
      error.value = permissionDenied(err)
        ? 'Microphone access was denied. Allow it in your browser settings and try again.'
        : 'Could not start the microphone. Check that a microphone is connected and try again.'
      return
    }
    if (token !== startToken) {
      for (const track of stream.getTracks()) track.stop()
      stream = null
      return
    }

    try {
      const Constructor = audioContextConstructor()
      if (!Constructor) throw new Error('Web Audio is unavailable')
      context = new Constructor()
      if (context.state === 'suspended') await context.resume()
      if (token !== startToken) {
        stop()
        return
      }
      source = context.createMediaStreamSource(stream)
      analyser = context.createAnalyser()
      analyser.fftSize = 2048
      source.connect(analyser)
      buffer = new Float32Array(analyser.fftSize)
      recent = []
      lastAnalysis = 0
      lastSignal = performance.now()
      hasSignal.value = false
      frequency.value = null
      note.value = ''
      cents.value = null
      clarity.value = 0
      status.value = 'listening'
      frame = requestAnimationFrame(loop)
    } catch (err) {
      stop()
      status.value = 'error'
      error.value =
        err instanceof Error
          ? err.message
          : 'Could not start the microphone. Try again.'
    }
  }

  function stop() {
    startToken += 1
    if (frame !== null) {
      cancelAnimationFrame(frame)
      frame = null
    }
    if (source) {
      source.disconnect()
      source = null
    }
    if (analyser) {
      analyser.disconnect()
      analyser = null
    }
    if (stream) {
      for (const track of stream.getTracks()) track.stop()
      stream = null
    }
    if (context) {
      void context.close()
      context = null
    }
    buffer = null
    recent = []
    hasSignal.value = false
    frequency.value = null
    note.value = ''
    cents.value = null
    clarity.value = 0
    status.value = 'idle'
  }

  onBeforeUnmount(stop)

  return {
    status,
    error,
    frequency,
    note,
    cents,
    clarity,
    hasSignal,
    a4,
    isSupported,
    setA4,
    start,
    stop,
  }
}
