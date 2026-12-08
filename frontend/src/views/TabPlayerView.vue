<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import * as alphaTab from '@coderline/alphatab'

import { apiDownload, saveBlob } from '../api/client'
import { downloadSongTab } from '../api/songs'
import {
  exportFileName,
  exportScore,
  NoTracksToExportError,
  SCORE_EXPORT_FORMATS,
  type ScoreExportFormat,
} from '../utils/scoreExport'
import {
  isScoreFileName,
  SCORE_ACCEPT,
  SCORE_EXTENSIONS_HINT,
  UNSUPPORTED_SCORE_MESSAGE,
} from '../utils/scoreFiles'

const route = useRoute()

const MAX_FILE_BYTES = 10 * 1024 * 1024

const scoreElement = ref<HTMLDivElement | null>(null)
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
const storedSource = ref(false)
const playbackSpeed = ref(1)
const masterVolume = ref(0.8)
const looping = ref(false)
const appliedSpeed = ref(1)
const appliedVolume = ref(0.8)
const appliedLooping = ref(false)
type TrackState = {
  index: number
  name: string
  muted: boolean
  solo: boolean
}

const tracks = ref<TrackState[]>([])
const selectedTrack = ref(0)
const appliedTrack = ref(0)
const appliedPosition = ref(0)
const muteCalls = ref(0)
const soloCalls = ref(0)
const lastMute = ref<{ index: number; muted: boolean } | null>(null)
const lastSolo = ref<{ index: number; solo: boolean } | null>(null)
const exportVisibleOnly = ref(false)
const exportError = ref('')
const downloadingOriginal = ref(false)
let loadedScore: alphaTab.model.Score | null = null

let api: alphaTab.AlphaTabApi | null = null
let playerTimer: number | null = null
let loadRequest = 0

// The server converts a stored MIDI file to MusicXML for the player, and
// that notation is only an approximation of the original.
const convertedFromMidi = computed(() => storedSource.value && route.query.format === 'midi')

const playLabel = computed(() => (playing.value ? 'Pause' : 'Play'))
const positionLabel = computed(
  () => `${formatTime(position.value)} / ${formatTime(duration.value)}`,
)

function formatTime(milliseconds: number): string {
  if (!Number.isFinite(milliseconds) || milliseconds <= 0) return '0:00'
  const totalSeconds = Math.floor(milliseconds / 1000)
  const minutes = Math.floor(totalSeconds / 60)
  const seconds = totalSeconds % 60
  return `${minutes}:${seconds.toString().padStart(2, '0')}`
}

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
  exportVisibleOnly.value = false
  exportError.value = ''
  loadedScore = null
}

function setError(message: string) {
  error.value = message
  loading.value = false
}

async function handleFile(file: File) {
  if (loading.value) return
  const requestId = ++loadRequest
  storedSource.value = false
  if (!isScoreFileName(file.name)) {
    setError(UNSUPPORTED_SCORE_MESSAGE)
    return
  }
  if (file.size > MAX_FILE_BYTES) {
    setError('That file is too large. The limit is 10 MB.')
    return
  }
  if (!api) {
    setError('The player is still starting. Try again in a moment.')
    return
  }

  error.value = ''
  loading.value = true
  fileName.value = file.name
  api.stop()
  resetScoreState()

  try {
    const data = await file.arrayBuffer()
    if (requestId !== loadRequest || !api) return
    const started = api.load(data, [0])
    if (started === false) {
      setError('This file could not be read as a score or tab.')
    }
  } catch {
    if (requestId === loadRequest) {
      setError('This file could not be read as a score or tab.')
    }
  }
}

async function onFileChange(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (file) await handleFile(file)
}

async function loadStoredTab() {
  if (loading.value) return
  const songId = route.query.song
  const tabId = route.query.tab
  if (typeof songId !== 'string' || typeof tabId !== 'string') return
  storedSource.value = true
  if (!api) {
    setError('The player could not start.')
    return
  }

  const requestId = ++loadRequest
  error.value = ''
  loading.value = true
  fileName.value = typeof route.query.name === 'string' ? route.query.name : 'Score'
  api?.stop()
  resetScoreState()

  try {
    const blob = await apiDownload(`/api/songs/${songId}/tabs/${tabId}/score`)
    const data = await blob.arrayBuffer()
    if (requestId !== loadRequest || !api) return
    const started = api.load(data, [0])
    if (started === false) {
      setError('This file could not be read as a score or tab.')
    }
  } catch (e: unknown) {
    if (requestId === loadRequest) {
      setError(e instanceof Error ? e.message : 'Could not load the stored file.')
    }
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

function downloadExport(format: ScoreExportFormat) {
  if (!api || !loadedScore) return
  exportError.value = ''
  const visibleTracks = exportVisibleOnly.value ? api.tracks.map((track) => track.index) : undefined
  try {
    const bytes = exportScore(loadedScore, format, visibleTracks)
    // The copy gives Blob a plain ArrayBuffer, which its types require.
    const blob = new Blob([new Uint8Array(bytes)], { type: SCORE_EXPORT_FORMATS[format].mimeType })
    saveBlob(blob, exportFileName(fileName.value, format))
  } catch (e: unknown) {
    if (e instanceof NoTracksToExportError) {
      exportError.value = e.message
      return
    }
    // alphaTab can fail on parts of a score it does not support writing.
    console.error(`Score export to ${format} failed`, e)
    const label = SCORE_EXPORT_FORMATS[format].label
    exportError.value = `Could not export this score as ${label}. Try the other format or the original file.`
  }
}

async function downloadOriginal() {
  const songId = route.query.song
  const tabId = route.query.tab
  if (typeof songId !== 'string' || typeof tabId !== 'string') return
  exportError.value = ''
  downloadingOriginal.value = true
  try {
    await downloadSongTab(songId, tabId, fileName.value)
  } catch (e: unknown) {
    exportError.value = e instanceof Error ? e.message : 'Could not download the original file.'
  } finally {
    downloadingOriginal.value = false
  }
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
  // Read back what alphaTab accepted; the e2e test checks these values.
  appliedSpeed.value = api.playbackSpeed
  appliedVolume.value = api.masterVolume
  appliedLooping.value = api.isLooping
}

function clearPlayerTimer() {
  if (playerTimer !== null) {
    window.clearTimeout(playerTimer)
    playerTimer = null
  }
}

function startPlayerTimer() {
  clearPlayerTimer()
  playerTimer = window.setTimeout(() => {
    if (playerReady.value) return
    playerTimedOut.value = true
    setError('The soundfont is taking too long to load. Check your connection and retry.')
  }, 15_000)
}

function createPlayer() {
  if (!scoreElement.value) return

  loadRequest += 1
  clearPlayerTimer()
  api?.destroy()
  api = null
  scoreElement.value.replaceChildren()
  playerReady.value = false
  playerTimedOut.value = false

  try {
    api = new alphaTab.AlphaTabApi(scoreElement.value, {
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
        scrollElement: scoreElement.value,
      },
    })

    applyPlaybackSettings()
    startPlayerTimer()

    api.playerReady.on(() => {
      playerReady.value = true
      clearPlayerTimer()
      if (playerTimedOut.value) {
        playerTimedOut.value = false
        error.value = ''
      }
    })
    api.player?.soundFontLoadFailed.on((soundFontError: Error) => {
      playerTimedOut.value = true
      clearPlayerTimer()
      setError(`Could not load the soundfont: ${soundFontError.message}`)
    })
    api.scoreLoaded.on((score) => {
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
    })
    api.playerStateChanged.on((args) => {
      playing.value = args.state === alphaTab.synth.PlayerState.Playing
      if (args.stopped) position.value = 0
    })
    api.playerPositionChanged.on((args) => {
      position.value = args.currentTime
      duration.value = args.endTime
      appliedPosition.value = args.currentTime
    })
    api.playerFinished.on(() => {
      playing.value = false
      position.value = 0
    })
    api.error.on((tabError) => {
      setError(`Could not load that file: ${tabError.message}`)
    })
  } catch {
    setError('This browser could not start the player.')
  }
}

function retryPlayer() {
  playerTimedOut.value = false
  playerReady.value = false
  error.value = ''
  resetScoreState()
  fileName.value = ''
  createPlayer()
  if (
    storedSource.value &&
    typeof route.query.song === 'string' &&
    typeof route.query.tab === 'string'
  ) {
    void loadStoredTab()
  }
}

watch([playbackSpeed, masterVolume, looping], applyPlaybackSettings)

watch(
  () => [route.query.song, route.query.tab],
  () => {
    if (typeof route.query.song === 'string' && typeof route.query.tab === 'string') {
      void loadStoredTab()
    }
  },
)

onMounted(() => {
  createPlayer()
  void loadStoredTab()
})

onBeforeUnmount(() => {
  loadRequest += 1
  clearPlayerTimer()
  api?.destroy()
  api = null
})
</script>

<template>
  <section class="tab-player">
    <header class="tab-player-header">
      <h1>Score and tab player</h1>
      <p v-if="storedSource">
        Open the file stored with this song and play it with the bundled soundfont. It stays in your
        private library.
      </p>
      <p v-else>
        Open a Guitar Pro or MusicXML file from this device and play it in the browser. The file
        stays local and is not uploaded.
      </p>
    </header>

    <section class="tool-card" aria-labelledby="tab-player-title">
      <div class="tool-heading">
        <div>
          <h2 id="tab-player-title">Load a file</h2>
          <p>
            Guitar Pro (GP3–GP8) or MusicXML files, up to 10 MB. Multi-track files get a track
            picker.
          </p>
        </div>
        <span class="tool-badge">{{ storedSource ? 'Private' : 'Local only' }}</span>
      </div>

      <label class="file-drop" for="tab-file">
        <span class="file-drop-title">{{ fileName || 'Choose a score or tab' }}</span>
        <span class="file-drop-hint">{{ SCORE_EXTENSIONS_HINT }}</span>
        <input
          id="tab-file"
          class="file-input"
          type="file"
          :accept="SCORE_ACCEPT"
          aria-label="Score or tab file"
          @change="onFileChange"
        />
      </label>

      <p v-if="error" class="tool-error" role="alert">{{ error }}</p>
      <p v-else-if="loading" class="tool-status" role="status">Loading the file…</p>
      <p v-else-if="!hasScore" class="tool-status">No file loaded yet.</p>
      <button
        v-if="playerTimedOut"
        class="btn-secondary retry-btn"
        type="button"
        @click="retryPlayer"
      >
        Retry player
      </button>

      <div v-if="hasScore" class="player">
        <div class="score-meta">
          <strong>{{ scoreTitle || fileName }}</strong>
          <span v-if="scoreArtist">{{ scoreArtist }}</span>
          <span v-if="trackLabel">{{ trackLabel }}</span>
        </div>
        <p v-if="convertedFromMidi" class="tool-status converted-note" role="note">
          Converted from MIDI: the notation is approximate. Download the song's file for the
          original MIDI.
        </p>
        <div class="player-controls">
          <button class="btn-primary" type="button" :disabled="!playerReady" @click="togglePlay">
            {{ playLabel }}
          </button>
          <button class="btn-secondary" type="button" @click="stop">Stop</button>
          <span class="player-time">{{ positionLabel }}</span>
          <span v-if="!playerReady" class="player-hint" role="status">Loading the soundfont…</span>
        </div>
        <div
          class="playback-settings"
          :data-speed="appliedSpeed.toFixed(2)"
          :data-volume="appliedVolume.toFixed(2)"
          :data-loop="String(appliedLooping)"
          :data-track="appliedTrack"
          :data-position="Math.round(appliedPosition)"
        >
          <label v-if="tracks.length > 1" class="setting">
            <span>Track</span>
            <select
              v-model.number="selectedTrack"
              class="track-select"
              aria-label="Track"
              @change="selectTrack(selectedTrack)"
            >
              <option v-for="track in tracks" :key="track.index" :value="track.index">
                {{ track.name }}
              </option>
            </select>
          </label>
          <label class="setting">
            <span>Seek</span>
            <input
              v-model.number="position"
              type="range"
              min="0"
              :max="duration || 0"
              step="100"
              :disabled="!duration"
              aria-label="Seek"
              @input="seek"
            />
            <span class="setting-value">{{ positionLabel }}</span>
          </label>
          <label class="setting">
            <span>Speed</span>
            <input
              v-model.number="playbackSpeed"
              type="range"
              min="0.5"
              max="1.5"
              step="0.05"
              aria-label="Playback speed"
            />
            <span class="setting-value">{{ Math.round(playbackSpeed * 100) }}%</span>
          </label>
          <label class="setting">
            <span>Volume</span>
            <input
              v-model.number="masterVolume"
              type="range"
              min="0"
              max="1"
              step="0.05"
              aria-label="Master volume"
            />
            <span class="setting-value">{{ Math.round(masterVolume * 100) }}%</span>
          </label>
          <label class="setting setting-check">
            <input v-model="looping" type="checkbox" />
            Loop
          </label>
        </div>
        <div
          v-if="tracks.length > 1"
          class="track-mixer"
          role="group"
          aria-label="Track mixer"
          :data-mute-calls="muteCalls"
          :data-solo-calls="soloCalls"
          :data-mutes="
            tracks
              .filter((track) => track.muted)
              .map((track) => track.index)
              .join(',')
          "
          :data-solos="
            tracks
              .filter((track) => track.solo)
              .map((track) => track.index)
              .join(',')
          "
          :data-last-mute="lastMute ? `${lastMute.index}:${lastMute.muted}` : ''"
          :data-last-solo="lastSolo ? `${lastSolo.index}:${lastSolo.solo}` : ''"
        >
          <div v-for="track in tracks" :key="track.index" class="track-mixer-row">
            <span class="track-mixer-name">{{ track.name }}</span>
            <button
              class="mixer-btn"
              :class="{ active: track.muted }"
              type="button"
              :aria-pressed="track.muted"
              :aria-label="`Mute ${track.name}`"
              @click="toggleMute(track)"
            >
              Mute
            </button>
            <button
              class="mixer-btn"
              :class="{ active: track.solo }"
              type="button"
              :aria-pressed="track.solo"
              :aria-label="`Solo ${track.name}`"
              @click="toggleSolo(track)"
            >
              Solo
            </button>
          </div>
        </div>
        <div class="score-export" role="group" aria-label="Download">
          <button
            v-if="storedSource"
            class="btn-secondary"
            type="button"
            :disabled="downloadingOriginal"
            @click="downloadOriginal"
          >
            Download original
          </button>
          <button class="btn-secondary" type="button" @click="downloadExport('midi')">
            Export MIDI
          </button>
          <button class="btn-secondary" type="button" @click="downloadExport('gp7')">
            Export Guitar Pro 7
          </button>
          <label v-if="tracks.length > 1" class="setting setting-check">
            <input v-model="exportVisibleOnly" type="checkbox" />
            Only the shown track
          </label>
        </div>
        <p v-if="exportError" class="tool-error" role="alert">{{ exportError }}</p>
      </div>

      <div ref="scoreElement" class="score" :class="{ 'score-empty': !hasScore }" />
    </section>
  </section>
</template>

<style scoped>
.tab-player {
  display: flex;
  flex-direction: column;
  gap: 1rem;
}
.tab-player-header h1 {
  margin: 0 0 0.25rem;
  font-size: 1.5rem;
}
.tab-player-header p {
  margin: 0;
  color: var(--text-muted);
}
.tool-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 1.25rem;
}
.tool-heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 1rem;
}
.tool-heading h2 {
  margin: 0 0 0.25rem;
  font-size: 1.15rem;
}
.tool-heading p {
  margin: 0;
  color: var(--text-muted);
  font-size: 0.85rem;
}
.tool-badge {
  flex: none;
  font-size: 0.7rem;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: var(--accent);
  border: 1px solid var(--border);
  border-radius: 999px;
  padding: 0.15rem 0.55rem;
}
.file-drop {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 0.35rem;
  margin: 1rem 0;
  padding: 1.25rem;
  border: 1px dashed var(--border);
  border-radius: 8px;
  cursor: pointer;
  text-align: center;
}
.file-drop:hover,
.file-drop:focus-within {
  border-color: var(--accent);
  background: var(--hover);
}
.file-drop-title {
  font-weight: 600;
  overflow-wrap: anywhere;
}
.file-drop-hint {
  color: var(--text-muted);
  font-size: 0.8rem;
}
.file-input {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0 0 0 0);
  white-space: nowrap;
  border: 0;
}
.tool-error {
  color: var(--danger);
  font-size: 0.85rem;
}
.retry-btn {
  margin-top: 0.5rem;
}
.tool-status,
.player-hint {
  color: var(--text-muted);
  font-size: 0.85rem;
}
.converted-note {
  margin: 0;
}
.player {
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
}
.score-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 0.35rem 0.75rem;
  font-size: 0.9rem;
}
.score-meta span {
  color: var(--text-muted);
}
.player-controls {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 0.5rem 0.75rem;
}
.score-export {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem 0.75rem;
}
.player-time {
  color: var(--text-muted);
  font-variant-numeric: tabular-nums;
  font-size: 0.85rem;
}
.playback-settings {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem 1rem;
}
.setting {
  display: flex;
  align-items: center;
  gap: 0.4rem;
  color: var(--text-muted);
  font-size: 0.8rem;
}
.setting input[type='range'] {
  width: 7rem;
  accent-color: var(--accent);
}
.setting-value {
  min-width: 2.5rem;
  text-align: right;
  font-variant-numeric: tabular-nums;
}
.setting-check {
  gap: 0.3rem;
}
.setting-check input {
  accent-color: var(--accent);
}
.track-select {
  padding: 0.2rem 0.35rem;
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: 4px;
  color: var(--text);
  font-size: 0.8rem;
}
.track-mixer {
  display: flex;
  flex-direction: column;
  gap: 0.35rem;
}
.track-mixer-row {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  font-size: 0.8rem;
}
.track-mixer-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.mixer-btn {
  border: 1px solid var(--border);
  background: transparent;
  color: var(--text-muted);
  border-radius: 4px;
  padding: 0.15rem 0.45rem;
  font-size: 0.75rem;
  cursor: pointer;
}
.mixer-btn.active {
  border-color: var(--accent);
  background: var(--accent);
  color: #1a1a1a;
  font-weight: 700;
}
.btn-primary,
.btn-secondary {
  border-radius: 4px;
  cursor: pointer;
  font-family: inherit;
  font-size: 0.9rem;
  padding: 0.45rem 0.9rem;
}
.btn-primary {
  border: 1px solid var(--accent);
  background: var(--accent);
  color: #000;
  font-weight: 600;
}
.btn-primary:disabled {
  cursor: not-allowed;
  opacity: 0.55;
}
.btn-secondary {
  border: 1px solid var(--border);
  background: transparent;
  color: var(--text);
}
.btn-secondary:hover,
.btn-primary:not(:disabled):hover {
  filter: brightness(1.1);
}
.score {
  width: 100%;
  min-height: 160px;
  margin-top: 1rem;
  overflow: auto;
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 6px;
  color: #000;
}
.score-empty {
  min-height: 120px;
  background: transparent;
  border-style: dashed;
}
</style>
