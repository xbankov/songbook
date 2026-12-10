<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'

import { apiDownload } from '../api/client'
import ScoreExport from '../components/ScoreExport.vue'
import TrackMixer from '../components/TrackMixer.vue'
import TransportBar from '../components/TransportBar.vue'
import { UNREADABLE_SCORE_MESSAGE, useAlphaTab } from '../composables/useAlphaTab'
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
  playerTimedOut,
  tracks,
  setError,
} = player
const storedSource = ref(false)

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

function retryPlayer() {
  player.restart()
  if (storedSource.value && storedTab.value) void loadStoredTab()
}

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
        <TransportBar :player="player" />
        <TrackMixer v-if="tracks.length > 1" :player="player" />
        <ScoreExport :player="player" :original="storedSource ? storedTab : null" />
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
.tool-status {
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
.btn-secondary {
  border-radius: 4px;
  cursor: pointer;
  font-family: inherit;
  font-size: 0.9rem;
  padding: 0.45rem 0.9rem;
  border: 1px solid var(--border);
  background: transparent;
  color: var(--text);
}
.btn-secondary:hover {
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
