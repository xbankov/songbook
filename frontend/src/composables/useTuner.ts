import { computed, onBeforeUnmount, ref } from 'vue'

import {
  clampA4,
  detectPitch,
  frequencyToReading,
  noteName,
  TUNER_PRESETS,
  type PitchReading,
} from '../utils/tuner'

type AudioContextConstructor = typeof AudioContext

function audioContextConstructor(): AudioContextConstructor | null {
  if (typeof window === 'undefined') return null
  const windowWithWebkit = window as typeof window & {
    webkitAudioContext?: AudioContextConstructor
  }
  return window.AudioContext ?? windowWithWebkit.webkitAudioContext ?? null
}

export function useTuner() {
  const isListening = ref(false)
  const reading = ref<PitchReading | null>(null)
  const error = ref('')
  const a4 = ref(440)
  const presetId = ref('guitar')
  const isSupported = ref(
    audioContextConstructor() !== null &&
      typeof navigator !== 'undefined' &&
      !!navigator.mediaDevices?.getUserMedia,
  )

  const preset = computed(
    () => TUNER_PRESETS.find((item) => item.id === presetId.value) ?? TUNER_PRESETS[0],
  )
  const note = computed(() => (reading.value ? noteName(reading.value) : ''))
  const cents = computed(() => reading.value?.cents ?? 0)
  const frequency = computed(() => reading.value?.frequency ?? 0)
  const closestString = computed(() => {
    if (!reading.value || !preset.value.notes.length) return ''
    const target = note.value
    let best = ''
    let bestDistance = Number.POSITIVE_INFINITY
    for (const candidate of preset.value.notes) {
      const distance = Math.abs(noteToMidi(candidate) - noteToMidi(target))
      if (distance < bestDistance) {
        bestDistance = distance
        best = candidate
      }
    }
    return bestDistance <= 2 ? best : ''
  })

  let context: AudioContext | null = null
  let stream: MediaStream | null = null
  let source: MediaStreamAudioSourceNode | null = null
  let analyser: AnalyserNode | null = null
  let buffer: Float32Array<ArrayBuffer> | null = null
  let animation: number | null = null
  let lastAnalysis = 0

  function cleanup() {
    if (animation !== null) {
      cancelAnimationFrame(animation)
      animation = null
    }
    if (source) {
      try {
        source.disconnect()
      } catch {
        // Already disconnected.
      }
      source = null
    }
    if (stream) {
      for (const track of stream.getTracks()) track.stop()
      stream = null
    }
    analyser = null
    buffer = null
    lastAnalysis = 0
    if (context) {
      void context.close().catch(() => {})
      context = null
    }
    isListening.value = false
    reading.value = null
  }

  function loop(timestamp = performance.now()) {
    if (!isListening.value || !analyser || !buffer || !context) return
    // ~20 analyses per second is plenty for a tuner and keeps mobile CPUs cool.
    if (timestamp - lastAnalysis >= 50) {
      lastAnalysis = timestamp
      analyser.getFloatTimeDomainData(buffer)
      const detected = detectPitch(buffer, context.sampleRate)
      reading.value = detected ? frequencyToReading(detected, a4.value) : null
    }
    animation = requestAnimationFrame(loop)
  }

  async function start() {
    error.value = ''
    if (!isSupported.value) {
      error.value = 'This browser does not support microphone pitch detection.'
      return
    }
    if (isListening.value) return

    try {
      const Constructor = audioContextConstructor()
      if (!Constructor) {
        error.value = 'This browser does not support the Web Audio API.'
        return
      }
      stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      context = new Constructor()
      await context.resume()
      source = context.createMediaStreamSource(stream)
      analyser = context.createAnalyser()
      analyser.fftSize = 2048
      source.connect(analyser)
      buffer = new Float32Array(analyser.fftSize)
      isListening.value = true
      animation = requestAnimationFrame(loop)
    } catch (e: unknown) {
      cleanup()
      const name = e instanceof DOMException ? e.name : ''
      error.value =
        name === 'NotAllowedError' || name === 'SecurityError'
          ? 'Microphone permission was denied. Allow it in the browser and try again.'
          : 'Could not access the microphone.'
    }
  }

  function stop() {
    cleanup()
  }

  function toggle() {
    if (isListening.value) stop()
    else void start()
  }

  function setA4(value: number) {
    a4.value = clampA4(value)
  }

  function setPreset(value: string) {
    if (TUNER_PRESETS.some((item) => item.id === value)) presetId.value = value
  }

  onBeforeUnmount(stop)

  return {
    isListening,
    reading,
    error,
    a4,
    presetId,
    preset,
    note,
    cents,
    frequency,
    closestString,
    isSupported,
    start,
    stop,
    toggle,
    setA4,
    setPreset,
  }
}

function noteToMidi(note: string): number {
  const match = /^([A-G][#b]?)(-?\d+)$/.exec(note)
  if (!match) return 0
  const names: Record<string, number> = {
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
  return (Number(match[2]) + 1) * 12 + (names[match[1]] ?? 0)
}
