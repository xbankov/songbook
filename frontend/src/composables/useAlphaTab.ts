import { computed, ref, watch, type Ref } from 'vue'
import * as alphaTab from '@coderline/alphatab'

import { exportScore, type ScoreExportFormat } from '../utils/scoreExport'

export type TrackState = {
  index: number
  name: string
  muted: boolean
  solo: boolean
}

// Messages for one way of loading a score: a local file or a stored tab.
export type LoadMessages = {
  notReady: string
  failed: (error: unknown) => string
}

export const UNREADABLE_SCORE_MESSAGE = 'This file could not be read as a score or tab.'
const SOUNDFONT_TIMEOUT_MS = 15_000

export function formatTime(milliseconds: number): string {
  if (!Number.isFinite(milliseconds) || milliseconds <= 0) return '0:00'
  const totalSeconds = Math.floor(milliseconds / 1000)
  const minutes = Math.floor(totalSeconds / 60)
  const seconds = totalSeconds % 60
  return `${minutes}:${seconds.toString().padStart(2, '0')}`
}

// Owns one alphaTab player rendered into `scoreElement`: loading scores,
// playback, tracks and the soundfont timeout. The caller starts it once the
// element is mounted and destroys it on unmount.
export function useAlphaTab(scoreElement: Ref<HTMLElement | null>) {
  const fileName = ref('')
  const scoreTitle = ref('')
  const scoreArtist = ref('')
  const trackLabel = ref('')
  const error = ref('')
  const loading = ref(false)
  const hasScore = ref(false)
  const playerReady = ref(false)
  const playerTimedOut = ref(false)
  const playing = ref(false)
  const position = ref(0)
  const duration = ref(0)
  const playbackSpeed = ref(1)
  const masterVolume = ref(0.8)
  const looping = ref(false)
  const tracks = ref<TrackState[]>([])
  const selectedTrack = ref(0)

  // What alphaTab accepted, read back after each change. The page shows
  // these as data attributes so the e2e tests can check them.
  const appliedSpeed = ref(1)
  const appliedVolume = ref(0.8)
  const appliedLooping = ref(false)
  const appliedTrack = ref(0)
  const appliedPosition = ref(0)
  const muteCalls = ref(0)
  const soloCalls = ref(0)
  const lastMute = ref<{ index: number; muted: boolean } | null>(null)
  const lastSolo = ref<{ index: number; solo: boolean } | null>(null)

  let loadedScore: alphaTab.model.Score | null = null
  let api: alphaTab.AlphaTabApi | null = null
  let playerTimer: ReturnType<typeof setTimeout> | null = null
  let loadRequest = 0

  const positionLabel = computed(
    () => `${formatTime(position.value)} / ${formatTime(duration.value)}`,
  )

  function resetScoreState() {
    hasScore.value = false
    playing.value = false
    position.value = 0
    duration.value = 0
    scoreTitle.value = ''
    scoreArtist.value = ''
    trackLabel.value = ''
    tracks.value = []
    selectedTrack.value = 0
    muteCalls.value = 0
    soloCalls.value = 0
    lastMute.value = null
    lastSolo.value = null
    loadedScore = null
  }

  function setError(message: string) {
    error.value = message
    loading.value = false
  }

  // Loads a score unless one is already loading. A load started later, or a
  // restart of the player, makes the result of this one be dropped.
  async function load(name: string, readData: () => Promise<ArrayBuffer>, messages: LoadMessages) {
    if (loading.value) return
    const requestId = ++loadRequest
    if (!api) {
      setError(messages.notReady)
      return
    }

    error.value = ''
    loading.value = true
    fileName.value = name
    api.stop()
    resetScoreState()

    try {
      const data = await readData()
      if (requestId !== loadRequest || !api) return
      const started = api.load(data, [0])
      if (started === false) setError(UNREADABLE_SCORE_MESSAGE)
    } catch (e: unknown) {
      if (requestId === loadRequest) setError(messages.failed(e))
    }
  }

  function togglePlay() {
    if (!api || !hasScore.value || !playerReady.value) return
    api.playPause()
  }

  function stop() {
    api?.stop()
    playing.value = false
    position.value = 0
  }

  function updateTrackLabel(index: number) {
    if (!loadedScore) return
    const selected = loadedScore.tracks[index]
    if (!selected) return
    const name = selected.name || `Track ${index + 1}`
    trackLabel.value =
      loadedScore.tracks.length > 1
        ? `${name} (track ${index + 1} of ${loadedScore.tracks.length})`
        : name
    appliedTrack.value = api?.tracks[0]?.index ?? index
  }

  function applyTrackAudioState() {
    if (!api || !loadedScore) return
    tracks.value.forEach((state) => {
      const track = loadedScore?.tracks[state.index]
      if (!track) return
      api?.changeTrackMute([track], state.muted)
      api?.changeTrackSolo([track], state.solo)
    })
  }

  function selectTrack(index: number) {
    if (!api || !loadedScore) return
    const track = loadedScore.tracks[index]
    if (!track) return
    selectedTrack.value = index
    api.renderTracks([track])
    updateTrackLabel(index)
    applyTrackAudioState()
  }

  function toggleMute(state: TrackState) {
    if (!api || !loadedScore) return
    const track = loadedScore.tracks[state.index]
    if (!track) return
    state.muted = !state.muted
    api.changeTrackMute([track], state.muted)
    lastMute.value = { index: state.index, muted: state.muted }
    muteCalls.value += 1
  }

  function toggleSolo(state: TrackState) {
    if (!api || !loadedScore) return
    const track = loadedScore.tracks[state.index]
    if (!track) return
    state.solo = !state.solo
    api.changeTrackSolo([track], state.solo)
    lastSolo.value = { index: state.index, solo: state.solo }
    soloCalls.value += 1
  }

  function seek() {
    if (!api || !duration.value) return
    api.timePosition = position.value
    appliedPosition.value = api.timePosition
  }

  function applyPlaybackSettings() {
    if (!api) return
    api.playbackSpeed = playbackSpeed.value
    api.masterVolume = masterVolume.value
    api.isLooping = looping.value
    appliedSpeed.value = api.playbackSpeed
    appliedVolume.value = api.masterVolume
    appliedLooping.value = api.isLooping
  }

  // Encodes the loaded score, or only the tracks on screen, in an export
  // format. Returns null when no score is loaded. Export errors propagate so
  // the caller can tell the user.
  function exportLoaded(format: ScoreExportFormat, shownTracksOnly: boolean): Uint8Array | null {
    if (!api || !loadedScore) return null
    const shown = shownTracksOnly ? api.tracks.map((track) => track.index) : undefined
    return exportScore(loadedScore, format, shown)
  }

  function clearPlayerTimer() {
    if (playerTimer !== null) {
      clearTimeout(playerTimer)
      playerTimer = null
    }
  }

  function startPlayerTimer() {
    clearPlayerTimer()
    playerTimer = setTimeout(() => {
      if (playerReady.value) return
      playerTimedOut.value = true
      setError('The soundfont is taking too long to load. Check your connection and retry.')
    }, SOUNDFONT_TIMEOUT_MS)
  }

  function onScoreLoaded(score: alphaTab.model.Score) {
    loading.value = false
    hasScore.value = true
    scoreTitle.value = score.title || ''
    scoreArtist.value = score.artist || ''
    loadedScore = score
    tracks.value = score.tracks.map((track, index) => ({
      index,
      name: track.name || `Track ${index + 1}`,
      muted: false,
      solo: false,
    }))
    selectedTrack.value = 0
    updateTrackLabel(0)
    applyTrackAudioState()
  }

  function listen(player: alphaTab.AlphaTabApi) {
    player.playerReady.on(() => {
      playerReady.value = true
      clearPlayerTimer()
      if (playerTimedOut.value) {
        playerTimedOut.value = false
        error.value = ''
      }
    })
    player.player?.soundFontLoadFailed.on((soundFontError: Error) => {
      playerTimedOut.value = true
      clearPlayerTimer()
      setError(`Could not load the soundfont: ${soundFontError.message}`)
    })
    player.scoreLoaded.on(onScoreLoaded)
    player.playerStateChanged.on((args) => {
      playing.value = args.state === alphaTab.synth.PlayerState.Playing
      if (args.stopped) position.value = 0
    })
    player.playerPositionChanged.on((args) => {
      position.value = args.currentTime
      duration.value = args.endTime
      appliedPosition.value = args.currentTime
    })
    player.playerFinished.on(() => {
      playing.value = false
      position.value = 0
    })
    player.error.on((tabError) => {
      setError(`Could not load that file: ${tabError.message}`)
    })
  }

  // Creates the player, replacing any earlier one.
  function start() {
    const element = scoreElement.value
    if (!element) return

    loadRequest += 1
    clearPlayerTimer()
    api?.destroy()
    api = null
    element.replaceChildren()
    playerReady.value = false
    playerTimedOut.value = false

    try {
      api = new alphaTab.AlphaTabApi(element, {
        core: {
          fontDirectory: `${import.meta.env.BASE_URL}font/`,
        },
        display: {
          layoutMode: alphaTab.LayoutMode.Page,
          scale: 0.9,
        },
        player: {
          playerMode: alphaTab.PlayerMode.EnabledSynthesizer,
          soundFont: `${import.meta.env.BASE_URL}soundfont/sonivox.sf2`,
          enableCursor: true,
          scrollElement: element,
        },
      })
      applyPlaybackSettings()
      startPlayerTimer()
      listen(api)
    } catch (e: unknown) {
      console.error('alphaTab player failed to start', e)
      setError('This browser could not start the player.')
    }
  }

  // Starts a fresh player after the soundfont failed or timed out. The
  // caller reloads its score afterwards.
  function restart() {
    playerTimedOut.value = false
    playerReady.value = false
    error.value = ''
    resetScoreState()
    fileName.value = ''
    start()
  }

  function destroy() {
    loadRequest += 1
    clearPlayerTimer()
    api?.destroy()
    api = null
  }

  watch([playbackSpeed, masterVolume, looping], applyPlaybackSettings)

  return {
    fileName,
    scoreTitle,
    scoreArtist,
    trackLabel,
    error,
    loading,
    hasScore,
    playerReady,
    playerTimedOut,
    playing,
    position,
    duration,
    positionLabel,
    playbackSpeed,
    masterVolume,
    looping,
    tracks,
    selectedTrack,
    appliedSpeed,
    appliedVolume,
    appliedLooping,
    appliedTrack,
    appliedPosition,
    muteCalls,
    soloCalls,
    lastMute,
    lastSolo,
    setError,
    load,
    togglePlay,
    stop,
    selectTrack,
    toggleMute,
    toggleSolo,
    seek,
    exportLoaded,
    start,
    restart,
    destroy,
  }
}

export type AlphaTabPlayer = ReturnType<typeof useAlphaTab>
