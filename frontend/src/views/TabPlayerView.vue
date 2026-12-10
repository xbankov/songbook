<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'

import { apiDownload, saveBlob } from '../api/client'
import { downloadSongTab } from '../api/songs'
import { UNREADABLE_SCORE_MESSAGE, useAlphaTab } from '../composables/useAlphaTab'
import {
  exportFileName,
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
const player = useAlphaTab(scoreElement)
const {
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
  togglePlay,
  stop,
  selectTrack,
  toggleMute,
  toggleSolo,
  seek,
} = player
const storedSource = ref(false)
const exportVisibleOnly = ref(false)
const exportError = ref('')
const downloadingOriginal = ref(false)

const playLabel = computed(() => (playing.value ? 'Pause' : 'Play'))

// The stored tab named in the URL, if any.
const storedTab = computed(() => {
  const { song, tab } = route.query
  return typeof song === 'string' && typeof tab === 'string' ? { songId: song, tabId: tab } : null
})

// The server converts a stored MIDI file to MusicXML for the player, and
// that notation is only an approximation of the original.
const convertedFromMidi = computed(() => storedSource.value && route.query.format === 'midi')

async function handleFile(file: File) {
  if (loading.value) return
  storedSource.value = false
  if (!isScoreFileName(file.name)) {
    setError(UNSUPPORTED_SCORE_MESSAGE)
    return
  }
  if (file.size > MAX_FILE_BYTES) {
    setError('That file is too large. The limit is 10 MB.')
    return
  }
  await player.load(file.name, () => file.arrayBuffer(), {
    notReady: 'The player is still starting. Try again in a moment.',
    failed: () => UNREADABLE_SCORE_MESSAGE,
  })
}

async function onFileChange(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (file) await handleFile(file)
}

async function loadStoredTab() {
  const stored = storedTab.value
  if (loading.value || !stored) return
  storedSource.value = true
  const name = typeof route.query.name === 'string' ? route.query.name : 'Score'
  await player.load(
    name,
    async () => {
      const blob = await apiDownload(`/api/songs/${stored.songId}/tabs/${stored.tabId}/score`)
      return blob.arrayBuffer()
    },
    {
      notReady: 'The player could not start.',
      failed: (e) => (e instanceof Error ? e.message : 'Could not load the stored file.'),
    },
  )
}

function downloadExport(format: ScoreExportFormat) {
  exportError.value = ''
  try {
    const bytes = player.exportLoaded(format, exportVisibleOnly.value)
    if (!bytes) return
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
  const stored = storedTab.value
  if (!stored) return
  exportError.value = ''
  downloadingOriginal.value = true
  try {
    await downloadSongTab(stored.songId, stored.tabId, fileName.value)
  } catch (e: unknown) {
    exportError.value = e instanceof Error ? e.message : 'Could not download the original file.'
  } finally {
    downloadingOriginal.value = false
  }
}

function retryPlayer() {
  player.restart()
  if (storedSource.value && storedTab.value) void loadStoredTab()
}

// The export options belong to one score, so they start over with each load.
watch(hasScore, (loaded) => {
  if (loaded) return
  exportVisibleOnly.value = false
  exportError.value = ''
})

watch(
  () => [route.query.song, route.query.tab],
  () => {
    if (storedTab.value) void loadStoredTab()
  },
)

onMounted(() => {
  player.start()
  void loadStoredTab()
})

onBeforeUnmount(player.destroy)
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
