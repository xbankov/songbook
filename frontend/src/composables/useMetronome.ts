import { onBeforeUnmount, ref, watch } from 'vue'
import {
  clampBeats,
  clampBpm,
  clampVolume,
  loadSettings,
  saveSettings,
  tapsToBpm,
} from '../utils/metronome'

const LOOKAHEAD_SECONDS = 0.1
const SCHEDULER_MS = 25
const CLICK_SECONDS = 0.06
const TAP_RESET_MS = 2000

type AudioContextConstructor = typeof AudioContext

function audioContextConstructor(): AudioContextConstructor | null {
  if (typeof window === 'undefined') return null
  const windowWithWebkit = window as typeof window & {
    webkitAudioContext?: AudioContextConstructor
  }
  return window.AudioContext ?? windowWithWebkit.webkitAudioContext ?? null
}

export function useMetronome() {
  const saved = loadSettings()
  const bpm = ref(saved.bpm)
  const beats = ref(saved.beats)
  const accent = ref(saved.accent)
  const volume = ref(saved.volume)
  const isRunning = ref(false)
  const activeBeat = ref(-1)
  const isSupported = ref(audioContextConstructor() !== null)

  let context: AudioContext | null = null
  let scheduler: number | null = null
  let animation: number | null = null
  let nextNoteTime = 0
  let beatIndex = 0
  let taps: number[] = []
  const pulses: { time: number; beat: number }[] = []
  const sources = new Set<OscillatorNode>()

  function setBpm(value: number) {
    bpm.value = clampBpm(value)
  }

  function nudgeBpm(delta: number) {
    setBpm(bpm.value + delta)
  }

  function setBeats(value: number) {
    beats.value = clampBeats(value)
  }

  function setVolume(value: number) {
    volume.value = clampVolume(value)
  }

  function tap() {
    const now = performance.now()
    if (taps.length && now - taps[taps.length - 1] > TAP_RESET_MS) {
      taps = []
    }
    taps.push(now)
    if (taps.length > 5) taps.shift()
    const tapped = tapsToBpm(taps)
    if (tapped !== null) setBpm(tapped)
  }

  function ensureContext(): AudioContext | null {
    const Constructor = audioContextConstructor()
    if (!Constructor) {
      isSupported.value = false
      return null
    }
    if (!context || context.state === 'closed') {
      try {
        context = new Constructor()
      } catch {
        isSupported.value = false
        return null
      }
    }
    if (context.state === 'suspended') {
      void context.resume().catch(() => {
        // The browser refused audio; the UI can still show the metronome.
      })
    }
    return context
  }

  function scheduleClick(time: number, beat: number) {
    if (!context) return
    const oscillator = context.createOscillator()
    const gain = context.createGain()
    const level = Math.max(0.0001, volume.value)
    const accented = accent.value && beat === 0
    oscillator.type = 'square'
    oscillator.frequency.setValueAtTime(accented ? 1400 : 900, time)
    gain.gain.setValueAtTime(0.0001, time)
    gain.gain.exponentialRampToValueAtTime(level, time + 0.002)
    gain.gain.exponentialRampToValueAtTime(0.0001, time + CLICK_SECONDS)
    oscillator.connect(gain)
    gain.connect(context.destination)
    oscillator.start(time)
    oscillator.stop(time + CLICK_SECONDS)
    sources.add(oscillator)
    oscillator.onended = () => sources.delete(oscillator)
  }

  function schedule() {
    if (!context) return
    while (nextNoteTime < context.currentTime + LOOKAHEAD_SECONDS) {
      const beat = beatIndex
      scheduleClick(nextNoteTime, beat)
      pulses.push({ time: nextNoteTime, beat })
      nextNoteTime += 60 / bpm.value
      beatIndex = (beatIndex + 1) % beats.value
    }
    if (pulses.length > 64) pulses.splice(0, pulses.length - 32)
  }

  function animate() {
    if (!context) return
    while (pulses.length && pulses[0].time <= context.currentTime) {
      activeBeat.value = pulses.shift()!.beat
    }
    animation = requestAnimationFrame(animate)
  }

  function start() {
    if (isRunning.value) return
    const audio = ensureContext()
    if (!audio) return
    isRunning.value = true
    beatIndex = 0
    pulses.length = 0
    nextNoteTime = audio.currentTime + 0.06
    schedule()
    // The timer only wakes the scheduler; click times come from the
    // AudioContext clock, so background timer throttling does not move the beat.
    scheduler = window.setInterval(schedule, SCHEDULER_MS)
    animation = requestAnimationFrame(animate)
  }

  function stop() {
    isRunning.value = false
    if (scheduler !== null) {
      window.clearInterval(scheduler)
      scheduler = null
    }
    if (animation !== null) {
      cancelAnimationFrame(animation)
      animation = null
    }
    for (const oscillator of sources) {
      try {
        oscillator.stop()
      } catch {
        // The oscillator may already have finished.
      }
    }
    sources.clear()
    pulses.length = 0
    activeBeat.value = -1
  }

  function toggle() {
    if (isRunning.value) stop()
    else start()
  }

  watch([bpm, beats, accent, volume], () => {
    saveSettings({
      bpm: bpm.value,
      beats: beats.value,
      accent: accent.value,
      volume: volume.value,
    })
  })

  onBeforeUnmount(() => {
    stop()
    if (context) {
      void context.close()
      context = null
    }
  })

  return {
    bpm,
    beats,
    accent,
    volume,
    isRunning,
    activeBeat,
    isSupported,
    setBpm,
    nudgeBpm,
    setBeats,
    setVolume,
    tap,
    start,
    stop,
    toggle,
  }
}
