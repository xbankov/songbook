import { onBeforeUnmount, ref, watch } from 'vue'
import {
  clampBeats,
  clampBpm,
  clampVolume,
  loadSettings,
  saveSettings,
  tapsToBpm,
  type MetronomeSettings,
} from '../utils/metronome'

const LOOKAHEAD_SECONDS = 0.1
const SCHEDULER_MS = 25
const CLICK_SECONDS = 0.06
const TAP_RESET_MS = 2000
const RESUME_ERROR =
  'The browser blocked audio playback. Press Start again or check the site sound settings.'
const BACKGROUND_ERROR =
  'Audio stopped when the tab was in the background. Press Start again.'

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
  const error = ref('')
  const persistenceError = ref(false)

  let context: AudioContext | null = null
  let scheduler: number | null = null
  let animation: number | null = null
  let nextNoteTime = 0
  let beatIndex = 0
  let taps: number[] = []
  let starting = false
  let startToken = 0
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

  function rebaseIfLate(audio: AudioContext) {
    if (nextNoteTime >= audio.currentTime) return
    const interval = 60 / bpm.value
    const skipped = Math.ceil((audio.currentTime - nextNoteTime) / interval)
    nextNoteTime += skipped * interval
    beatIndex = (beatIndex + skipped) % beats.value
  }

  function schedule() {
    if (!context) return
    // The tab may have been throttled while hidden. Drop the overdue beats
    // instead of firing them together, then continue on the current beat.
    rebaseIfLate(context)
    while (nextNoteTime < context.currentTime + LOOKAHEAD_SECONDS) {
      beatIndex %= beats.value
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

  async function start() {
    if (isRunning.value || starting) return
    starting = true
    const token = ++startToken
    error.value = ''
    const audio = ensureContext()
    if (!audio) {
      starting = false
      return
    }
    if (audio.state !== 'running') {
      try {
        await audio.resume()
      } catch {
        if (token === startToken) {
          starting = false
          error.value = RESUME_ERROR
        }
        return
      }
    }
    if (token !== startToken) return
    starting = false
    if (audio.state !== 'running') {
      error.value = RESUME_ERROR
      return
    }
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
    startToken += 1
    starting = false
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
    else void start()
  }

  function resumeAfterBackground() {
    if (!isRunning.value || document.visibilityState !== 'visible') return
    const audio = context
    if (!audio || audio.state === 'running' || audio.state === 'closed') return
    void audio
      .resume()
      .then(() => {
        if (!isRunning.value || context !== audio) return
        beatIndex = 0
        pulses.length = 0
        nextNoteTime = audio.currentTime + 0.06
        error.value = ''
      })
      .catch(() => {
        error.value = BACKGROUND_ERROR
        stop()
      })
  }

  watch(beats, (value) => {
    beatIndex %= value
    pulses.length = 0
    if (activeBeat.value >= value) activeBeat.value = -1
  })

  watch([bpm, beats, accent, volume], (values, previous) => {
    const changed: Partial<MetronomeSettings> = {}
    if (values[0] !== previous[0]) changed.bpm = values[0]
    if (values[1] !== previous[1]) changed.beats = values[1]
    if (values[2] !== previous[2]) changed.accent = values[2]
    if (values[3] !== previous[3]) changed.volume = values[3]
    if (!Object.keys(changed).length) return
    persistenceError.value = !saveSettings(changed)
  })

  if (typeof document !== 'undefined') {
    document.addEventListener('visibilitychange', resumeAfterBackground)
  }

  onBeforeUnmount(() => {
    if (typeof document !== 'undefined') {
      document.removeEventListener('visibilitychange', resumeAfterBackground)
    }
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
    error,
    persistenceError,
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
