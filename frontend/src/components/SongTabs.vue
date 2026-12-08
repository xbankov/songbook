<script setup lang="ts">
import { ref, watch } from 'vue'

import AppNotice from './AppNotice.vue'
import {
  deleteSongTab,
  downloadSongTab,
  listSongTabs,
  setDefaultSongTab,
  uploadSongTab,
  type SongTab,
} from '../api/songs'
import {
  isSongFileName,
  scoreFormatLabel,
  SONG_FILE_ACCEPT,
  UNSUPPORTED_SONG_FILE_MESSAGE,
} from '../utils/scoreFiles'

const MAX_TAB_BYTES = 10 * 1024 * 1024

const props = defineProps<{
  songId: string
  songTitle?: string
}>()

const tabs = ref<SongTab[]>([])
const loading = ref(false)
const uploading = ref(false)
const error = ref('')
const notice = ref('')
const deletingId = ref<string | null>(null)
const settingDefaultId = ref<string | null>(null)
let loadRequest = 0
let defaultRequest = 0

async function loadTabs(): Promise<boolean> {
  const request = ++loadRequest
  loading.value = true
  error.value = ''
  try {
    const result = await listSongTabs(props.songId)
    if (request !== loadRequest) return false
    tabs.value = result
    return true
  } catch (e: unknown) {
    if (request !== loadRequest) return false
    tabs.value = []
    error.value = e instanceof Error ? e.message : 'Could not load tabs'
    return false
  } finally {
    if (request === loadRequest) loading.value = false
  }
}

watch(
  () => props.songId,
  () => {
    void loadTabs()
  },
  { immediate: true },
)

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function formatDate(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleDateString()
}

function playTarget(tab: SongTab) {
  return {
    name: 'TabPlayer',
    query: {
      song: props.songId,
      tab: tab.id,
      name: tab.filename,
      format: tab.format,
    },
  }
}

async function upload(file: File) {
  if (!isSongFileName(file.name)) {
    error.value = UNSUPPORTED_SONG_FILE_MESSAGE
    return
  }
  if (file.size > MAX_TAB_BYTES) {
    error.value = 'That file is too large. The limit is 10 MB.'
    return
  }

  uploading.value = true
  error.value = ''
  notice.value = ''
  try {
    await uploadSongTab(props.songId, file)
    if (!(await loadTabs())) return
    notice.value = `Added ${file.name}`
  } catch (e: unknown) {
    error.value = e instanceof Error ? e.message : 'Could not upload the tab'
  } finally {
    uploading.value = false
  }
}

async function onFileChange(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (file) await upload(file)
}

async function makeDefault(tab: SongTab) {
  if (settingDefaultId.value !== null) return
  const request = ++defaultRequest
  settingDefaultId.value = tab.id
  error.value = ''
  notice.value = ''
  try {
    await setDefaultSongTab(props.songId, tab.id)
    if (!(await loadTabs())) return
    if (request !== defaultRequest) return
    notice.value = `${tab.filename} is now the default tab`
  } catch (e: unknown) {
    if (request === defaultRequest) {
      error.value = e instanceof Error ? e.message : 'Could not set the default tab'
    }
  } finally {
    if (request === defaultRequest) settingDefaultId.value = null
  }
}

async function remove(tab: SongTab) {
  if (!confirm(`Delete ${tab.filename}?`)) return
  deletingId.value = tab.id
  error.value = ''
  notice.value = ''
  try {
    await deleteSongTab(props.songId, tab.id)
    if (!(await loadTabs())) return
    notice.value = `Deleted ${tab.filename}`
  } catch (e: unknown) {
    error.value = e instanceof Error ? e.message : 'Could not delete the tab'
  } finally {
    deletingId.value = null
  }
}

async function download(tab: SongTab) {
  error.value = ''
  try {
    await downloadSongTab(props.songId, tab.id, tab.filename)
  } catch (e: unknown) {
    error.value = e instanceof Error ? e.message : 'Could not download the tab'
  }
}
</script>

<template>
  <section class="tabs-section" aria-labelledby="tabs-title">
    <div class="tabs-heading">
      <div>
        <h2 id="tabs-title">Scores and tabs</h2>
        <p>
          Attach a Guitar Pro (GP3–GP8), MusicXML or MIDI file to
          {{ songTitle || 'this song' }} and play it with the bundled soundfont.
        </p>
      </div>
      <label class="btn-secondary upload-label">
        {{ uploading ? 'Uploading…' : 'Add file' }}
        <input
          class="file-input"
          type="file"
          :accept="SONG_FILE_ACCEPT"
          aria-label="Add score or tab"
          :disabled="uploading"
          @change="onFileChange"
        />
      </label>
    </div>

    <AppNotice v-if="error" type="error" :message="error" />
    <AppNotice v-if="notice" type="success" :message="notice" />

    <p v-if="loading" class="tab-status" role="status">Loading tabs…</p>
    <p v-else-if="!tabs.length" class="tab-status">
      No scores or tabs yet. Add a Guitar Pro, MusicXML or MIDI file to practise the exact part.
    </p>

    <ul v-else class="tab-list">
      <li v-for="tab in tabs" :key="tab.id" class="tab-row">
        <div class="tab-info">
          <strong class="tab-name">{{ tab.filename }}</strong>
          <span class="tab-meta">
            {{ scoreFormatLabel(tab.format) }} · {{ formatSize(tab.size) }}
            <template v-if="formatDate(tab.created_at)">
              · {{ formatDate(tab.created_at) }}
            </template>
          </span>
          <span v-if="tab.is_default" class="tab-default">Default</span>
        </div>
        <div class="tab-actions">
          <router-link class="btn-primary" :to="playTarget(tab)">Play</router-link>
          <button
            v-if="!tab.is_default"
            class="btn-secondary"
            type="button"
            :disabled="settingDefaultId !== null"
            @click="makeDefault(tab)"
          >
            {{ settingDefaultId === tab.id ? 'Saving…' : 'Set default' }}
          </button>
          <button class="btn-secondary" type="button" @click="download(tab)">Download</button>
          <button
            class="btn-danger"
            type="button"
            :disabled="deletingId === tab.id"
            @click="remove(tab)"
          >
            {{ deletingId === tab.id ? 'Deleting…' : 'Delete' }}
          </button>
        </div>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.tabs-section {
  margin: 1rem 0;
  padding: 1rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 8px;
}
.tabs-heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 1rem;
}
.tabs-heading h2 {
  margin: 0 0 0.25rem;
  font-size: 1.1rem;
}
.tabs-heading p {
  margin: 0;
  color: var(--text-muted);
  font-size: 0.85rem;
}
.upload-label {
  flex: none;
  display: inline-block;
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
.tab-status {
  margin: 1rem 0 0;
  color: var(--text-muted);
  font-size: 0.85rem;
}
.tab-list {
  list-style: none;
  margin: 1rem 0 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 0.6rem;
}
.tab-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
  padding: 0.65rem 0.75rem;
  border: 1px solid var(--border);
  border-radius: 6px;
}
.tab-info {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 0.35rem 0.6rem;
  min-width: 0;
}
.tab-name {
  overflow-wrap: anywhere;
}
.tab-meta {
  color: var(--text-muted);
  font-size: 0.8rem;
}
.tab-default {
  color: var(--accent);
  border: 1px solid var(--border);
  border-radius: 999px;
  padding: 0.05rem 0.45rem;
  font-size: 0.7rem;
  text-transform: uppercase;
  letter-spacing: 0.05em;
}
.tab-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem;
  justify-content: flex-end;
}
.btn-primary,
.btn-secondary,
.btn-danger {
  border-radius: 4px;
  cursor: pointer;
  font-family: inherit;
  font-size: 0.8rem;
  padding: 0.35rem 0.65rem;
  text-decoration: none;
}
.btn-primary {
  border: 1px solid var(--accent);
  background: var(--accent);
  color: #1a1a1a;
  font-weight: 700;
}
.btn-secondary {
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--text);
}
.btn-danger {
  border: 1px solid var(--danger);
  background: transparent;
  color: var(--danger);
}
.btn-primary:hover,
.btn-secondary:hover,
.btn-danger:hover {
  filter: brightness(1.08);
}
.btn-primary:disabled,
.btn-secondary:disabled,
.btn-danger:disabled {
  cursor: not-allowed;
  opacity: 0.55;
}
@media (max-width: 640px) {
  .tabs-heading,
  .tab-row {
    flex-direction: column;
    align-items: stretch;
  }
  .tab-actions {
    justify-content: flex-start;
  }
}
@media print {
  .tabs-section {
    display: none;
  }
}
</style>
