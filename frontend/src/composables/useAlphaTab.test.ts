import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { effectScope, nextTick, ref } from 'vue'
import * as alphaTab from '@coderline/alphatab'
import { exportScore } from '../utils/scoreExport'
import { formatTime, UNREADABLE_SCORE_MESSAGE, useAlphaTab } from './useAlphaTab'

// A minimal stand-in for alphaTab's event emitters.
class Emitter<T = void> {
  private handlers: ((arg: T) => void)[] = []
  on(handler: (arg: T) => void) {
    this.handlers.push(handler)
  }
  emit(arg: T) {
    this.handlers.forEach((handler) => handler(arg))
  }
}

type FakeTrack = { index: number; name: string }

// Records what the composable asks of the player, so no browser is needed.
class FakeApi {
  static last: FakeApi | null = null
  static failNext = false
  playerReady = new Emitter()
  scoreLoaded = new Emitter<{ title: string; artist: string; tracks: FakeTrack[] }>()
  playerStateChanged = new Emitter<{ state: number; stopped: boolean }>()
  playerPositionChanged = new Emitter<{ currentTime: number; endTime: number }>()
  playerFinished = new Emitter()
  error = new Emitter<Error>()
  player = { soundFontLoadFailed: new Emitter<Error>() }
  tracks: FakeTrack[] = []
  playbackSpeed = 1
  masterVolume = 1
  isLooping = false
  timePosition = 0
  loadResult: boolean = true
  load = vi.fn(() => this.loadResult)
  stop = vi.fn()
  playPause = vi.fn()
  destroy = vi.fn()
  renderTracks = vi.fn((tracks: FakeTrack[]) => {
    this.tracks = tracks
  })
  changeTrackMute = vi.fn()
  changeTrackSolo = vi.fn()
  constructor() {
    if (FakeApi.failNext) {
      FakeApi.failNext = false
      throw new Error('no web workers')
    }
    FakeApi.last = this
  }
}

vi.mock('@coderline/alphatab', () => ({
  AlphaTabApi: vi.fn(function (this: unknown) {
    return new FakeApi()
  }),
  LayoutMode: { Page: 0 },
  PlayerMode: { EnabledSynthesizer: 1 },
  synth: { PlayerState: { Paused: 0, Playing: 1 } },
}))

vi.mock('../utils/scoreExport', () => ({
  exportScore: vi.fn(() => new Uint8Array([1, 2, 3])),
}))

const messages = {
  notReady: 'not ready',
  failed: (e: unknown) => (e instanceof Error ? e.message : 'failed'),
}

const twoTracks = {
  title: 'Two Track Study',
  artist: 'Tester',
  tracks: [
    { index: 0, name: 'Guitar' },
    { index: 1, name: '' },
  ],
}

function setup() {
  const element = { replaceChildren: vi.fn() } as unknown as HTMLElement
  const scope = effectScope()
  const player = scope.run(() => useAlphaTab(ref(element)))!
  return { player, scope, element }
}

function api(): FakeApi {
  if (!FakeApi.last) throw new Error('player was not created')
  return FakeApi.last
}

async function loadTwoTracks(player: ReturnType<typeof useAlphaTab>) {
  await player.load('two.gp', async () => new ArrayBuffer(4), messages)
  api().tracks = [twoTracks.tracks[0]]
  api().scoreLoaded.emit(twoTracks)
}

beforeEach(() => {
  FakeApi.last = null
  vi.useFakeTimers()
  vi.spyOn(console, 'error').mockImplementation(() => {})
})

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.mocked(exportScore).mockClear()
})

describe('formatTime', () => {
  it('formats milliseconds as minutes and seconds', () => {
    expect(formatTime(0)).toBe('0:00')
    expect(formatTime(65_400)).toBe('1:05')
    expect(formatTime(Number.NaN)).toBe('0:00')
    expect(formatTime(-5)).toBe('0:00')
  })
})

describe('useAlphaTab', () => {
  it('does not load before the player is started', async () => {
    const { player } = setup()
    const readData = vi.fn(async () => new ArrayBuffer(1))

    await player.load('song.gp', readData, messages)

    expect(player.error.value).toBe('not ready')
    expect(player.loading.value).toBe(false)
    expect(readData).not.toHaveBeenCalled()
  })

  it('starts the player with the current playback settings', () => {
    const { player, element } = setup()
    player.playbackSpeed.value = 1.25

    player.start()

    expect(element.replaceChildren).toHaveBeenCalled()
    expect(alphaTab.AlphaTabApi).toHaveBeenCalledWith(element, expect.any(Object))
    expect(api().playbackSpeed).toBe(1.25)
    expect(player.appliedSpeed.value).toBe(1.25)
    expect(player.appliedVolume.value).toBe(0.8)
  })

  it('loads a score and lists its tracks', async () => {
    const { player } = setup()
    player.start()

    await player.load('two.gp', async () => new ArrayBuffer(4), messages)
    expect(player.loading.value).toBe(true)
    expect(player.fileName.value).toBe('two.gp')
    expect(api().load).toHaveBeenCalledWith(expect.any(ArrayBuffer), [0])

    api().scoreLoaded.emit(twoTracks)

    expect(player.loading.value).toBe(false)
    expect(player.hasScore.value).toBe(true)
    expect(player.scoreTitle.value).toBe('Two Track Study')
    expect(player.scoreArtist.value).toBe('Tester')
    expect(player.tracks.value.map((track) => track.name)).toEqual(['Guitar', 'Track 2'])
    expect(player.trackLabel.value).toBe('Guitar (track 1 of 2)')
  })

  it('ignores a new load while one is running', async () => {
    const { player } = setup()
    player.start()
    await player.load('one.gp', async () => new ArrayBuffer(1), messages)
    const second = vi.fn(async () => new ArrayBuffer(1))

    await player.load('two.gp', second, messages)

    expect(second).not.toHaveBeenCalled()
    expect(player.fileName.value).toBe('one.gp')
  })

  it('reports a score alphaTab refuses to load', async () => {
    const { player } = setup()
    player.start()
    api().loadResult = false

    await player.load('bad.gp', async () => new ArrayBuffer(1), messages)

    expect(player.error.value).toBe(UNREADABLE_SCORE_MESSAGE)
    expect(player.loading.value).toBe(false)
  })

  it('reports a failed read with the given message', async () => {
    const { player } = setup()
    player.start()

    await player.load(
      'stored.gp',
      async () => {
        throw new Error('Not found')
      },
      messages,
    )

    expect(player.error.value).toBe('Not found')
    expect(player.loading.value).toBe(false)
  })

  it('drops a load that finishes after the player was destroyed', async () => {
    const { player } = setup()
    player.start()
    const created = api()
    let finish: (data: ArrayBuffer) => void = () => {}
    const pending = player.load(
      'slow.gp',
      () => new Promise((resolve) => (finish = resolve)),
      messages,
    )

    player.destroy()
    finish(new ArrayBuffer(1))
    await pending

    expect(created.destroy).toHaveBeenCalled()
    expect(created.load).not.toHaveBeenCalled()
  })

  it('reports alphaTab load errors', async () => {
    const { player } = setup()
    player.start()
    await player.load('two.gp', async () => new ArrayBuffer(4), messages)

    api().error.emit(new Error('bad header'))

    expect(player.error.value).toBe('Could not load that file: bad header')
    expect(player.loading.value).toBe(false)
  })

  it('reports and logs a player that cannot start', () => {
    const { player } = setup()
    FakeApi.failNext = true

    player.start()

    expect(player.error.value).toBe('This browser could not start the player.')
    expect(console.error).toHaveBeenCalled()
  })

  it('times out when the soundfont does not load, and clears it once ready', () => {
    const { player } = setup()
    player.start()

    vi.advanceTimersByTime(15_000)
    expect(player.playerTimedOut.value).toBe(true)
    expect(player.error.value).toMatch(/taking too long/)

    api().playerReady.emit()
    expect(player.playerReady.value).toBe(true)
    expect(player.playerTimedOut.value).toBe(false)
    expect(player.error.value).toBe('')
  })

  it('does not time out once the player is ready', () => {
    const { player } = setup()
    player.start()
    api().playerReady.emit()

    vi.advanceTimersByTime(20_000)

    expect(player.playerTimedOut.value).toBe(false)
    expect(player.error.value).toBe('')
  })

  it('reports a soundfont that fails to load', () => {
    const { player } = setup()
    player.start()

    api().player.soundFontLoadFailed.emit(new Error('404'))

    expect(player.playerTimedOut.value).toBe(true)
    expect(player.error.value).toBe('Could not load the soundfont: 404')
  })

  it('restarts with a new player and an empty score', async () => {
    const { player } = setup()
    player.start()
    const first = api()
    await loadTwoTracks(player)

    player.restart()

    expect(first.destroy).toHaveBeenCalled()
    expect(api()).not.toBe(first)
    expect(player.hasScore.value).toBe(false)
    expect(player.fileName.value).toBe('')
    expect(player.tracks.value).toEqual([])
  })

  it('plays only when a score and the soundfont are ready', async () => {
    const { player } = setup()
    player.start()
    player.togglePlay()
    expect(api().playPause).not.toHaveBeenCalled()

    await loadTwoTracks(player)
    api().playerReady.emit()
    player.togglePlay()

    expect(api().playPause).toHaveBeenCalledTimes(1)
  })

  it('follows the player state and position', async () => {
    const { player } = setup()
    player.start()
    await loadTwoTracks(player)

    api().playerStateChanged.emit({ state: 1, stopped: false })
    api().playerPositionChanged.emit({ currentTime: 1500, endTime: 60_000 })
    expect(player.playing.value).toBe(true)
    expect(player.positionLabel.value).toBe('0:01 / 1:00')
    expect(player.appliedPosition.value).toBe(1500)

    api().playerFinished.emit()
    expect(player.playing.value).toBe(false)
    expect(player.position.value).toBe(0)
  })

  it('seeks only when the score has a length', async () => {
    const { player } = setup()
    player.start()
    await loadTwoTracks(player)
    player.position.value = 500
    player.seek()
    expect(api().timePosition).toBe(0)

    api().playerPositionChanged.emit({ currentTime: 0, endTime: 60_000 })
    player.position.value = 2000
    player.seek()

    expect(api().timePosition).toBe(2000)
    expect(player.appliedPosition.value).toBe(2000)
  })

  it('switches the shown track and keeps mute and solo', async () => {
    const { player } = setup()
    player.start()
    await loadTwoTracks(player)
    player.toggleMute(player.tracks.value[0])
    api().changeTrackMute.mockClear()

    player.selectTrack(1)

    expect(api().renderTracks).toHaveBeenCalledWith([twoTracks.tracks[1]])
    expect(player.selectedTrack.value).toBe(1)
    expect(player.appliedTrack.value).toBe(1)
    expect(player.trackLabel.value).toBe('Track 2 (track 2 of 2)')
    expect(api().changeTrackMute).toHaveBeenCalledWith([twoTracks.tracks[0]], true)
  })

  it('mutes and solos tracks and counts the calls', async () => {
    const { player } = setup()
    player.start()
    await loadTwoTracks(player)

    player.toggleMute(player.tracks.value[0])
    player.toggleSolo(player.tracks.value[1])

    expect(player.tracks.value[0].muted).toBe(true)
    expect(api().changeTrackMute).toHaveBeenLastCalledWith([twoTracks.tracks[0]], true)
    expect(player.muteCalls.value).toBe(1)
    expect(player.lastMute.value).toEqual({ index: 0, muted: true })
    expect(player.tracks.value[1].solo).toBe(true)
    expect(player.soloCalls.value).toBe(1)
    expect(player.lastSolo.value).toEqual({ index: 1, solo: true })
  })

  it('applies speed, volume and looping changes', async () => {
    const { player } = setup()
    player.start()

    player.playbackSpeed.value = 0.75
    player.masterVolume.value = 0.5
    player.looping.value = true
    await nextTick()

    expect(api().playbackSpeed).toBe(0.75)
    expect(player.appliedVolume.value).toBe(0.5)
    expect(player.appliedLooping.value).toBe(true)
  })

  it('exports the whole score or only the shown track', async () => {
    const { player } = setup()
    player.start()
    expect(player.exportLoaded('midi', false)).toBeNull()

    await loadTwoTracks(player)
    player.exportLoaded('midi', false)
    player.exportLoaded('gp7', true)

    expect(exportScore).toHaveBeenNthCalledWith(1, twoTracks, 'midi', undefined)
    expect(exportScore).toHaveBeenNthCalledWith(2, twoTracks, 'gp7', [0])
  })

  it('stops the player and the timer when destroyed', () => {
    const { player } = setup()
    player.start()

    player.destroy()
    vi.advanceTimersByTime(20_000)

    expect(api().destroy).toHaveBeenCalled()
    expect(player.playerTimedOut.value).toBe(false)
  })
})
