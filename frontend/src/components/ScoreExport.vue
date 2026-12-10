<script setup lang="ts">
import { ref } from 'vue'

import { saveBlob } from '../api/client'
import { downloadSongTab } from '../api/songs'
import type { AlphaTabPlayer } from '../composables/useAlphaTab'
import {
  exportFileName,
  NoTracksToExportError,
  SCORE_EXPORT_FORMATS,
  type ScoreExportFormat,
} from '../utils/scoreExport'

// `original` is the stored tab the score came from; null for a local file.
const props = defineProps<{
  player: AlphaTabPlayer
  original: { songId: string; tabId: string } | null
}>()

const { fileName, tracks, exportLoaded } = props.player

const shownTrackOnly = ref(false)
const exportError = ref('')
const downloadingOriginal = ref(false)

function downloadExport(format: ScoreExportFormat) {
  exportError.value = ''
  try {
    const bytes = exportLoaded(format, shownTrackOnly.value)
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
  if (!props.original) return
  exportError.value = ''
  downloadingOriginal.value = true
  try {
    await downloadSongTab(props.original.songId, props.original.tabId, fileName.value)
  } catch (e: unknown) {
    exportError.value = e instanceof Error ? e.message : 'Could not download the original file.'
  } finally {
    downloadingOriginal.value = false
  }
}
</script>

<template>
  <div class="score-export" role="group" aria-label="Download">
    <button
      v-if="original"
      class="btn-secondary"
      type="button"
      :disabled="downloadingOriginal"
      @click="downloadOriginal"
    >
      Download original
    </button>
    <button class="btn-secondary" type="button" @click="downloadExport('midi')">Export MIDI</button>
    <button class="btn-secondary" type="button" @click="downloadExport('gp7')">
      Export Guitar Pro 7
    </button>
    <label v-if="tracks.length > 1" class="setting-check">
      <input v-model="shownTrackOnly" type="checkbox" />
      Only the shown track
    </label>
  </div>
  <p v-if="exportError" class="export-error" role="alert">{{ exportError }}</p>
</template>

<style scoped>
.score-export {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem 0.75rem;
}
.setting-check {
  display: flex;
  align-items: center;
  gap: 0.3rem;
  color: var(--text-muted);
  font-size: 0.8rem;
}
.setting-check input {
  accent-color: var(--accent);
}
.export-error {
  color: var(--danger);
  font-size: 0.85rem;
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
</style>
