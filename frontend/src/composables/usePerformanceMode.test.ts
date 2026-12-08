import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { effectScope, nextTick, ref } from 'vue'
import {
  MAX_FONT_SIZE,
  MIN_FONT_SIZE,
  clampFontSize,
  performanceKeyAction,
  usePerformanceMode,
} from './usePerformanceMode'

// The unit tests run in Node, so the few DOM classes and globals the
// composable touches are replaced by small stand-ins.
class FakeElement {
  isContentEditable = false
}
class FakeButton extends FakeElement {}
class FakeInput extends FakeElement {}
class FakeTextArea extends FakeElement {}
class FakeSelect extends FakeElement {}

function keyEvent(key: string, init: Partial<KeyboardEvent> = {}): KeyboardEvent {
  return {
    key,
    altKey: false,
    ctrlKey: false,
    metaKey: false,
    shiftKey: false,
    target: null,
    preventDefault: vi.fn(),
    ...init,
  } as unknown as KeyboardEvent
}

function fakeStage(lines: number) {
  return {
    querySelectorAll: () => ({ length: lines }),
    querySelector: () => null,
    requestFullscreen: vi.fn(async () => {}),
  } as unknown as HTMLElement
}

let fakeDocument: {
  fullscreenElement: unknown
  exitFullscreen: ReturnType<typeof vi.fn>
  visibilityState: string
}
let release: ReturnType<typeof vi.fn>

beforeEach(() => {
  vi.stubGlobal('HTMLElement', FakeElement)
  vi.stubGlobal('HTMLButtonElement', FakeButton)
  vi.stubGlobal('HTMLInputElement', FakeInput)
  vi.stubGlobal('HTMLTextAreaElement', FakeTextArea)
  vi.stubGlobal('HTMLSelectElement', FakeSelect)
  fakeDocument = {
    fullscreenElement: null,
    exitFullscreen: vi.fn(async () => {}),
    visibilityState: 'visible',
  }
  vi.stubGlobal('document', fakeDocument)
  vi.stubGlobal('window', {
    matchMedia: () => ({ matches: false }),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  })
  release = vi.fn(async () => {})
  vi.stubGlobal('navigator', { wakeLock: { request: vi.fn(async () => ({ release })) } })
  // Lifecycle hooks have no component here; their warnings are expected.
  vi.spyOn(console, 'warn').mockImplementation(() => {})
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

function setup(lines = 3, queryOn = ref(false)) {
  const stage = ref<HTMLElement | null>(fakeStage(lines))
  const setQueryOn = vi.fn()
  const scope = effectScope()
  const mode = scope.run(() =>
    usePerformanceMode(stage, { queryOn: () => queryOn.value, setQueryOn }),
  )!
  return { mode, stage, setQueryOn, scope }
}

describe('performanceKeyAction', () => {
  it('maps navigation keys to actions', () => {
    expect(performanceKeyAction(keyEvent('ArrowDown'))).toBe('next')
    expect(performanceKeyAction(keyEvent('PageDown'))).toBe('next')
    expect(performanceKeyAction(keyEvent(' '))).toBe('next')
    expect(performanceKeyAction(keyEvent('ArrowUp'))).toBe('previous')
    expect(performanceKeyAction(keyEvent('PageUp'))).toBe('previous')
    expect(performanceKeyAction(keyEvent('Home'))).toBe('first')
    expect(performanceKeyAction(keyEvent('Escape'))).toBe('exit')
    expect(performanceKeyAction(keyEvent('a'))).toBeNull()
  })

  it('leaves browser shortcuts alone', () => {
    expect(performanceKeyAction(keyEvent('ArrowLeft', { altKey: true }))).toBeNull()
    expect(performanceKeyAction(keyEvent(' ', { shiftKey: true }))).toBeNull()
    expect(performanceKeyAction(keyEvent('ArrowDown', { ctrlKey: true }))).toBeNull()
  })

  it('lets a focused button and text fields keep their keys', () => {
    const button = new FakeButton() as unknown as EventTarget
    expect(performanceKeyAction(keyEvent(' ', { target: button }))).toBeNull()
    expect(performanceKeyAction(keyEvent('Enter', { target: button }))).toBeNull()
    expect(performanceKeyAction(keyEvent('ArrowDown', { target: button }))).toBe('next')
    const input = new FakeInput() as unknown as EventTarget
    expect(performanceKeyAction(keyEvent('ArrowDown', { target: input }))).toBeNull()
    const editable = Object.assign(new FakeElement(), { isContentEditable: true })
    expect(
      performanceKeyAction(keyEvent('Home', { target: editable as unknown as EventTarget })),
    ).toBeNull()
  })
})

describe('clampFontSize', () => {
  it('keeps the size in range and rounds to one decimal', () => {
    expect(clampFontSize(0.1)).toBe(MIN_FONT_SIZE)
    expect(clampFontSize(9)).toBe(MAX_FONT_SIZE)
    expect(clampFontSize(1.4 + 0.1)).toBe(1.5)
  })
})

describe('usePerformanceMode', () => {
  it('enters with the URL, wake lock and full screen, and exits again', async () => {
    const { mode, stage, setQueryOn } = setup()

    await mode.enter()
    expect(mode.performance.value).toBe(true)
    expect(setQueryOn).toHaveBeenCalledWith(true)
    expect(stage.value!.requestFullscreen).toHaveBeenCalled()

    fakeDocument.fullscreenElement = stage.value
    await mode.exit()
    expect(mode.performance.value).toBe(false)
    expect(setQueryOn).toHaveBeenLastCalledWith(false)
    expect(release).toHaveBeenCalled()
    expect(fakeDocument.exitFullscreen).toHaveBeenCalled()
  })

  it('still enters when full screen is refused', async () => {
    const { mode, stage } = setup()
    vi.mocked(stage.value!.requestFullscreen).mockRejectedValue(new Error('not allowed'))

    await mode.enter()
    expect(mode.performance.value).toBe(true)
  })

  it('keeps the active line inside the song', async () => {
    const { mode } = setup(3)
    await mode.enter()

    mode.step(1)
    mode.step(1)
    mode.step(1)
    expect(mode.activeLine.value).toBe(2)
    mode.selectLine(-5)
    expect(mode.activeLine.value).toBe(0)
  })

  it('follows key presses only while active', async () => {
    const { mode } = setup(3)
    const down = keyEvent('ArrowDown')
    mode.onKey(down)
    expect(down.preventDefault).not.toHaveBeenCalled()

    await mode.enter()
    mode.onKey(keyEvent('ArrowDown'))
    expect(mode.activeLine.value).toBe(1)
    mode.onKey(keyEvent('Home'))
    expect(mode.activeLine.value).toBe(0)
    mode.onKey(keyEvent('Escape'))
    await nextTick()
    expect(mode.performance.value).toBe(false)
  })

  it('follows the URL without writing it back', async () => {
    const queryOn = ref(false)
    const { mode, setQueryOn } = setup(3, queryOn)

    queryOn.value = true
    await nextTick()
    expect(mode.performance.value).toBe(true)
    queryOn.value = false
    await nextTick()
    expect(mode.performance.value).toBe(false)
    expect(setQueryOn).not.toHaveBeenCalled()
  })

  it('changes the font size within limits', () => {
    const { mode } = setup()
    mode.changeFont(0.1)
    expect(mode.fontSize.value).toBe(1.5)
    for (let i = 0; i < 40; i++) mode.changeFont(0.1)
    expect(mode.fontSize.value).toBe(MAX_FONT_SIZE)
  })
})
