<script setup lang="ts">
import { computed, nextTick, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useSongStore } from '../stores/songs'
import { usePerformanceMode } from '../composables/usePerformanceMode'
import { useSongDetail } from '../composables/useSongDetail'
import { useVersionHistory } from '../composables/useVersionHistory'
import PerformanceToolbar from '../components/PerformanceToolbar.vue'
import SuggestedKeyPanel from '../components/SuggestedKeyPanel.vue'
import VersionHistory from '../components/VersionHistory.vue'
import SongSources from '../components/SongSources.vue'
import SongDisplay from '../components/SongDisplay.vue'
import SongListeningLinks from '../components/SongListeningLinks.vue'
import SongTabs from '../components/SongTabs.vue'
import ChordDiagram from '../components/ChordDiagram.vue'
import AppNotice from '../components/AppNotice.vue'
import YouTubeCard from '../components/YouTubeCard.vue'
import { setYoutubeLink, type SongResponse } from '../api/songs'
import { apiDelete, apiUpload, downloadFile, openFile } from '../api/client'

const route = useRoute()
const router = useRouter()
const store = useSongStore()

const addVideoButton = ref<HTMLButtonElement | null>(null)
const youtubeLinkInput = ref<HTMLInputElement | null>(null)
const youtubeCard = ref<InstanceType<typeof YouTubeCard> | null>(null)
const keyNotice = ref('')
const selectedChord = ref<string | null>(null)
const hasAudio = ref(false)
const recording = ref(false)
const pdfError = ref('')
const audioError = ref('')
const exportError = ref('')
const storedYoutubeUrl = computed(() => {
  const value = store.current?.metadata?.youtube_url
  return typeof value === 'string' ? value : ''
})
const youtubeId = computed(() => {
  const match = storedYoutubeUrl.value.match(/[?&]v=([A-Za-z0-9_-]{11})(?:&|$)/)
  return match ? match[1] : ''
})
// Kept here rather than in the card so that leaving performance mode shows
// the player again in the state the user left it.
const videoPlaying = ref(false)
const editingYoutube = ref(false)
const youtubeInput = ref('')
const youtubeError = ref('')
let mediaRecorder: MediaRecorder | null = null
let audioChunks: Blob[] = []

const stage = ref<HTMLElement | null>(null)
const performanceMode = usePerformanceMode(stage, {
  queryOn: () => route.query.performance === '1',
  setQueryOn: setPerformanceQuery,
})
const {
  performance,
  activeLine,
  fontSize,
  autoScroll,
  scrollSpeed,
  toggleScroll,
  changeSpeed,
  exit: exitPerformance,
  toggle: togglePerformance,
  selectLine,
  step,
  changeFont,
} = performanceMode

const { song, analysis, sources, chords, refreshAnalysis } = useSongDetail(
  () => route.params.id as string,
  (loaded) => {
    versionHistory.reset()
    videoPlaying.value = false
    editingYoutube.value = false
    youtubeError.value = ''
    keyNotice.value = ''
    if (!loaded) return
    hasAudio.value = !!loaded.metadata?.audio_file
    performanceMode.reset()
  },
)

// reactive() lets the template read the panel state without .value.
const versionHistory = reactive(
  useVersionHistory(() => route.params.id as string, {
    onRestored: refreshAnalysis,
    openForked: (forked) => void router.push(`/songs/${forked.id}?created=1`),
  }),
)

function setPerformanceQuery(on: boolean) {
  const query = { ...route.query }
  if (on) query.performance = '1'
  else delete query.performance
  void router.replace({ query })
}

const successNotice = computed(() => {
  if (route.query.created) return 'Song created'
  if (route.query.imported) return 'Song imported'
  return ''
})

async function removeSong() {
  if (confirm('Delete this song? All versions will be lost.')) {
    await store.deleteSong(route.params.id as string)
    router.push('/songs')
  }
}

async function printSong() {
  pdfError.value = ''
  try {
    await openFile(`/api/export/song/${route.params.id}/pdf`)
  } catch (e: unknown) {
    pdfError.value = e instanceof Error ? e.message : 'Could not open PDF'
  }
}

function printBrowser() {
  router.push({
    name: 'SongPrint',
    params: { id: route.params.id },
  })
}

async function downloadChordPro() {
  if (!song.value || song.value.id !== route.params.id) return
  exportError.value = ''
  try {
    await downloadFile(
      `/api/songs/${song.value.id}/export?format=chordpro`,
      `${song.value.title}.cho`,
    )
  } catch (e: unknown) {
    exportError.value = e instanceof Error ? e.message : 'Could not download ChordPro'
  }
}

// The control that opened the link form is unmounted while the form is
// shown, so focus is moved by hand instead of falling back to the page.
async function startYoutubeEdit() {
  youtubeInput.value = storedYoutubeUrl.value
  youtubeError.value = ''
  editingYoutube.value = true
  await nextTick()
  youtubeLinkInput.value?.focus()
}

async function focusVideoControl() {
  await nextTick()
  if (youtubeId.value) youtubeCard.value?.focus()
  else addVideoButton.value?.focus()
}

function cancelYoutubeEdit() {
  editingYoutube.value = false
  void focusVideoControl()
}

function onListeningLinksUpdated(updated: SongResponse) {
  // Ignore a late response after navigating to another song.
  if (route.params.id === updated.id) store.current = updated
}

async function saveYoutube(url: string | null) {
  youtubeError.value = ''
  const songId = route.params.id as string
  try {
    const updated = await setYoutubeLink(songId, url)
    // Ignore a late response after navigating to another song.
    if (route.params.id !== songId) return
    store.current = updated
    editingYoutube.value = false
    videoPlaying.value = false
    await focusVideoControl()
  } catch (e: unknown) {
    if (route.params.id !== songId) return
    youtubeError.value = e instanceof Error ? e.message : 'Could not save the YouTube link'
  }
}

async function startRecording() {
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
    mediaRecorder = new MediaRecorder(stream)
    audioChunks = []
    mediaRecorder.ondataavailable = (e) => {
      if (e.data.size > 0) audioChunks.push(e.data)
    }
    mediaRecorder.onstop = async () => {
      stream.getTracks().forEach((t) => t.stop())
      const blob = new Blob(audioChunks, { type: 'audio/webm' })
      const formData = new FormData()
      formData.append('file', blob, 'recording.webm')
      audioError.value = ''
      try {
        await apiUpload(`/api/songs/${route.params.id}/audio`, formData)
        hasAudio.value = true
      } catch (e: unknown) {
        audioError.value = e instanceof Error ? e.message : 'Upload failed'
      }
    }
    mediaRecorder.start()
    recording.value = true
  } catch (e: unknown) {
    audioError.value = e instanceof Error ? e.message : 'Recording failed'
  }
}

function stopRecording() {
  if (mediaRecorder && mediaRecorder.state !== 'inactive') {
    mediaRecorder.stop()
    recording.value = false
  }
}

async function deleteAudio() {
  if (!confirm('Delete audio recording?')) return
  audioError.value = ''
  try {
    await apiDelete(`/api/songs/${route.params.id}/audio`)
    hasAudio.value = false
  } catch (e: unknown) {
    audioError.value = e instanceof Error ? e.message : 'Could not delete recording'
  }
}
</script>

<template>
  <div class="detail-page">
    <div v-if="store.loading" class="loading">Loading...</div>
    <div v-else-if="!song" class="error">Song not found</div>
    <div
      v-else-if="performance"
      ref="stage"
      class="play-stage"
      :style="{ '--song-font-size': `${fontSize}rem` }"
    >
      <PerformanceToolbar
        :auto-scroll="autoScroll"
        :scroll-speed="scrollSpeed"
        @exit="exitPerformance()"
        @step="step"
        @font="changeFont"
        @toggle-scroll="toggleScroll"
        @speed="changeSpeed"
      />

      <SongDisplay
        :chordpro="song.body"
        :title="song.title"
        :artist="song.artist"
        :capo="song.capo"
        :song-key="song.key"
        :suggested-key="analysis?.suggested_key ?? null"
        :columns-override="1"
        :active-line="activeLine"
        hide-controls
        class="play-song"
        @line-select="selectLine"
      />
    </div>
    <template v-else>
      <AppNotice v-if="successNotice" type="success" :message="successNotice" />
      <AppNotice v-if="pdfError" type="error" :message="pdfError" />
      <AppNotice v-if="audioError" type="error" :message="audioError" />
      <AppNotice v-if="exportError" type="error" :message="exportError" />

      <div class="detail-actions">
        <button @click="togglePerformance" class="btn-secondary" :aria-pressed="performance">
          Performance
        </button>
        <router-link :to="`/songs/${song.id}/edit`" class="btn-secondary">Edit</router-link>
        <button @click="printSong" class="btn-secondary">PDF</button>
        <button @click="downloadChordPro" class="btn-secondary">ChordPro</button>
        <button @click="printBrowser" class="btn-secondary">Print</button>
        <button @click="versionHistory.toggle" class="btn-secondary">
          {{ versionHistory.open ? 'Hide History' : 'History' }}
        </button>
        <button @click="removeSong" class="btn-danger">Delete</button>
        <router-link to="/songs" class="btn-secondary">Back</router-link>
      </div>

      <AppNotice v-if="versionHistory.error" type="error" :message="versionHistory.error" />
      <AppNotice v-if="versionHistory.notice" type="success" :message="versionHistory.notice" />
      <AppNotice v-if="keyNotice" type="success" :message="keyNotice" />

      <VersionHistory
        v-if="versionHistory.open"
        :versions="versionHistory.versions"
        :loading="versionHistory.loading"
        :restoring="versionHistory.restoring"
        :favorites="versionHistory.favorites"
        @favorite="versionHistory.toggleFavorite"
        @link="versionHistory.copyLink"
        @fork="versionHistory.fork"
        @restore="versionHistory.restore"
      />

      <SuggestedKeyPanel
        v-if="analysis?.suggested_key"
        :analysis="analysis"
        :song-id="song.id"
        @applied="keyNotice = $event"
      />

      <div class="media-row">
        <div class="media-main">
          <div class="audio-section">
            <button v-if="!recording && !hasAudio" @click="startRecording" class="btn-secondary">
              Record Audio
            </button>
            <button v-if="recording" @click="stopRecording" class="btn-danger">
              Stop Recording
            </button>
            <template v-if="hasAudio">
              <audio
                :src="`/api/songs/${route.params.id}/audio`"
                controls
                class="audio-player"
                preload="none"
              ></audio>
              <button @click="deleteAudio" class="btn-danger-sm" title="Delete audio">×</button>
            </template>
            <button
              v-if="!youtubeId && !editingYoutube"
              ref="addVideoButton"
              class="btn-secondary add-video"
              @click="startYoutubeEdit"
            >
              <span aria-hidden="true">▶</span> Add video
            </button>
          </div>

          <div v-if="editingYoutube || youtubeError" class="youtube-section">
            <AppNotice v-if="youtubeError" type="error" :message="youtubeError" />
            <form
              v-if="editingYoutube"
              class="youtube-form"
              @submit.prevent="saveYoutube(youtubeInput.trim() || null)"
            >
              <input
                ref="youtubeLinkInput"
                v-model="youtubeInput"
                class="youtube-input"
                type="text"
                inputmode="url"
                placeholder="https://www.youtube.com/watch?v=…"
                aria-label="YouTube link"
              />
              <button type="submit" class="btn-secondary">Save</button>
              <button type="button" class="btn-secondary" @click="cancelYoutubeEdit">Cancel</button>
            </form>
          </div>

          <SongTabs :song-id="song.id" :song-title="song.title" />
        </div>
        <!-- Beside the song tools rather than a full-width row above the song. -->
        <YouTubeCard
          v-if="youtubeId && !editingYoutube"
          ref="youtubeCard"
          v-model:playing="videoPlaying"
          :video-id="youtubeId"
          :song-title="song.title"
          @change="startYoutubeEdit"
          @remove="saveYoutube(null)"
        />
      </div>

      <SongListeningLinks :key="song.id" :song="song" @updated="onListeningLinksUpdated" />

      <div v-if="chords.length" class="chord-diagrams">
        <ChordDiagram
          v-for="c in chords"
          :key="c"
          :chord="c"
          @click="selectedChord = selectedChord === c ? null : c"
          class="chord-item"
        />
      </div>

      <SongDisplay
        :chordpro="song.body"
        :title="song.title"
        :artist="song.artist"
        :capo="song.capo"
        :song-key="song.key"
        :suggested-key="analysis?.suggested_key ?? null"
      />

      <SongSources :song="song" :sources="sources" />
    </template>
  </div>
</template>

<style scoped>
/* Performance mode covers the nav bar and page chrome without changing the
   app layout (the old play view's stage, now on the song page). */
.play-stage {
  position: fixed;
  inset: 0;
  z-index: 1000;
  overflow-y: auto;
  background: var(--bg);
  color: var(--text);
  padding: 0 1rem 50vh;
}
.play-song {
  max-width: 1100px;
  margin: 0 auto;
  cursor: pointer;
}
.detail-actions {
  display: flex;
  gap: 0.5rem;
  margin-bottom: 1rem;
  flex-wrap: wrap;
}
.btn-secondary {
  padding: 0.4rem 0.8rem;
  background: var(--surface);
  border: 1px solid var(--border);
  color: var(--text);
  border-radius: 4px;
  cursor: pointer;
  text-decoration: none;
  font-size: 0.85rem;
}
.btn-secondary:hover {
  border-color: var(--accent);
}
.btn-danger {
  padding: 0.4rem 0.8rem;
  background: transparent;
  border: 1px solid #e74c3c;
  color: #e74c3c;
  border-radius: 4px;
  cursor: pointer;
  font-size: 0.85rem;
}
.btn-danger:hover {
  background: #e74c3c;
  color: #fff;
}
.loading,
.error {
  text-align: center;
  padding: 2rem;
}
.chord-diagrams {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  margin-bottom: 1rem;
  padding: 0.75rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 6px;
}
.chord-item {
  cursor: pointer;
}
.media-row {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  gap: 0.75rem;
  margin-bottom: 1rem;
}
.media-main {
  flex: 1 1 320px;
  min-width: 0;
}
.audio-section {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem;
  min-width: 0;
  padding: 0.5rem 0.75rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 4px;
}
.youtube-section {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 0.5rem;
  margin-top: 0.75rem;
}
.youtube-form {
  display: flex;
  flex: 1;
  gap: 0.5rem;
  flex-wrap: wrap;
}
.youtube-input {
  flex: 1;
  min-width: 220px;
  padding: 0.4rem 0.5rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 4px;
  color: var(--text);
}
@media print {
  .youtube-section,
  .add-video {
    display: none !important;
  }
}
.audio-player {
  flex: 1;
  max-width: 300px;
  height: 36px;
}
.btn-danger-sm {
  background: none;
  border: none;
  color: var(--danger);
  font-size: 1.2rem;
  cursor: pointer;
}
</style>
