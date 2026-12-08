import { nextTick, onBeforeUnmount, onMounted, ref, watch, type Ref } from 'vue'
import { useAutoScroll } from './useAutoScroll'

// Performance mode turns the song page into a full-screen, large-text view
// with one highlighted line that follows the keyboard and taps.

export const MIN_FONT_SIZE = 0.8
export const MAX_FONT_SIZE = 3
const DEFAULT_FONT_SIZE = 1.4

export type PerformanceAction = 'next' | 'previous' | 'first' | 'exit'

interface WakeLockSentinel {
  release: () => Promise<void>
}

export function clampFontSize(value: number): number {
  return Math.round(Math.max(MIN_FONT_SIZE, Math.min(MAX_FONT_SIZE, value)) * 10) / 10
}

function isTextField(target: EventTarget | null): boolean {
  return (
    target instanceof HTMLInputElement ||
    target instanceof HTMLTextAreaElement ||
    target instanceof HTMLSelectElement ||
    (target instanceof HTMLElement && target.isContentEditable)
  )
}

// Maps a key press to a performance action, or null when the key belongs to
// the browser, a focused button or a text field.
export function performanceKeyAction(event: KeyboardEvent): PerformanceAction | null {
  // Leave browser shortcuts (Alt+Left = back, Shift+Space, ...) alone.
  if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return null
  const target = event.target
  // Space/Enter on a focused toolbar button press that button.
  if (target instanceof HTMLButtonElement && (event.key === ' ' || event.key === 'Enter')) {
    return null
  }
  if (isTextField(target)) return null
  switch (event.key) {
    case 'ArrowDown':
    case 'ArrowRight':
    case 'PageDown':
    case ' ':
      return 'next'
    case 'ArrowUp':
    case 'ArrowLeft':
    case 'PageUp':
      return 'previous'
    case 'Home':
      return 'first'
    case 'Escape':
      return 'exit'
    default:
      return null
  }
}

export interface PerformanceModeOptions {
  // Whether the page URL asks for performance mode (?performance=1).
  queryOn: () => boolean
  // Keeps the URL in step when the user turns the mode on or off.
  setQueryOn: (on: boolean) => void
}

export function usePerformanceMode(
  stage: Ref<HTMLElement | null>,
  { queryOn, setQueryOn }: PerformanceModeOptions,
) {
  const performance = ref(false)
  const activeLine = ref(0)
  const fontSize = ref(DEFAULT_FONT_SIZE)
  const scroll = useAutoScroll(stage)
  let wakeLock: WakeLockSentinel | null = null
  let unmounted = false

  async function requestFullscreen() {
    await nextTick()
    const element = stage.value
    if (!element || document.fullscreenElement) return
    try {
      await element.requestFullscreen()
    } catch {
      // Not supported (e.g. iOS Safari): the fixed stage still fills the window.
    }
  }

  function releaseWakeLock() {
    void wakeLock?.release().catch(() => {})
    wakeLock = null
  }

  async function keepScreenOn() {
    try {
      const nav = navigator as Navigator & {
        wakeLock?: { request: (type: 'screen') => Promise<WakeLockSentinel> }
      }
      const sentinel = (await nav.wakeLock?.request('screen')) ?? null
      if (unmounted || !performance.value) {
        void sentinel?.release().catch(() => {})
        return
      }
      // Overlapping requests (mount + quick toggle): keep only the newest.
      const previous = wakeLock
      wakeLock = sentinel
      if (previous && previous !== sentinel) void previous.release().catch(() => {})
    } catch {
      // Denied or unsupported: the screen may dim, but the mode still works.
      wakeLock = null
    }
  }

  async function enter(updateQuery = true) {
    if (performance.value) return
    performance.value = true
    activeLine.value = 0
    if (updateQuery) setQueryOn(true)
    void keepScreenOn()
    await requestFullscreen()
  }

  async function exit(updateQuery = true) {
    if (!performance.value) return
    performance.value = false
    scroll.stop()
    releaseWakeLock()
    if (updateQuery) setQueryOn(false)
    if (document.fullscreenElement) {
      try {
        await document.exitFullscreen()
      } catch {
        // The browser already left full screen.
      }
    }
  }

  function toggle() {
    if (performance.value) void exit()
    else void enter()
  }

  function selectLine(index: number) {
    const total = stage.value?.querySelectorAll('[data-line]').length ?? 0
    if (total === 0) return
    activeLine.value = Math.max(0, Math.min(total - 1, index))
  }

  function step(delta: number) {
    selectLine(activeLine.value + delta)
  }

  function changeFont(delta: number) {
    fontSize.value = clampFontSize(fontSize.value + delta)
  }

  // Called when another song loads into the page.
  function reset() {
    activeLine.value = 0
    if (performance.value) void requestFullscreen()
  }

  watch(activeLine, async (index) => {
    if (!performance.value) return
    await nextTick()
    const line = stage.value?.querySelector(`[data-line="${index}"]`)
    const reduceMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
    // Keep the current line mid-screen. Jump rather than animate while
    // autoscroll runs, so its frames do not fight the line scroll.
    line?.scrollIntoView?.({
      block: 'center',
      behavior: scroll.autoScroll.value || reduceMotion ? 'auto' : 'smooth',
    })
  })

  watch(queryOn, (on) => {
    if (on && !performance.value) void enter(false)
    else if (!on && performance.value) void exit(false)
  })

  function onKey(event: KeyboardEvent) {
    if (!performance.value) return
    const action = performanceKeyAction(event)
    if (!action) return
    event.preventDefault()
    if (action === 'next') step(1)
    else if (action === 'previous') step(-1)
    else if (action === 'first') selectLine(0)
    else void exit()
  }

  function onVisibility() {
    // The browser drops the wake lock when the tab is hidden.
    if (document.visibilityState === 'visible' && performance.value) void keepScreenOn()
  }

  onMounted(() => {
    window.addEventListener('keydown', onKey)
    document.addEventListener('visibilitychange', onVisibility)
    if (queryOn()) void enter(false)
  })

  onBeforeUnmount(() => {
    unmounted = true
    window.removeEventListener('keydown', onKey)
    document.removeEventListener('visibilitychange', onVisibility)
    scroll.stop()
    releaseWakeLock()
    if (document.fullscreenElement) void document.exitFullscreen().catch(() => {})
  })

  return {
    performance,
    activeLine,
    fontSize,
    autoScroll: scroll.autoScroll,
    scrollSpeed: scroll.speed,
    toggleScroll: scroll.toggle,
    changeSpeed: scroll.changeSpeed,
    enter,
    exit,
    toggle,
    selectLine,
    step,
    changeFont,
    reset,
    onKey,
  }
}
