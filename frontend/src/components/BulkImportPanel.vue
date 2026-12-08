<script setup lang="ts">
import { ref } from 'vue'
import { importFiles, previewImportFiles, type BatchEntry } from '../api/songs'
import { useSongStore } from '../stores/songs'
import GuitarProImport from './GuitarProImport.vue'

const emit = defineEmits<{
  // Songs were added; the message says how many.
  imported: [message: string]
  notice: [type: 'info' | 'error', message: string]
  close: []
}>()

const store = useSongStore()
const bulkText = ref('')
const bulkImporting = ref(false)
const batchInput = ref<HTMLInputElement | null>(null)
const batchFiles = ref<File[]>([])
const batchEntries = ref<BatchEntry[]>([])
const batchSelected = ref<Set<number>>(new Set())
const batchPreviewing = ref(false)
const batchImporting = ref(false)

async function doBulkImport() {
  if (!bulkText.value.trim()) return
  bulkImporting.value = true
  try {
    const imported = await store.bulkImport(bulkText.value)
    bulkText.value = ''
    emit('close')
    emit('imported', `Imported ${imported.length} song${imported.length === 1 ? '' : 's'}`)
  } catch (e: unknown) {
    emit('notice', 'error', e instanceof Error ? e.message : 'Bulk import failed')
  } finally {
    bulkImporting.value = false
  }
}

function resetBatchImport() {
  batchFiles.value = []
  batchEntries.value = []
  batchSelected.value = new Set()
  if (batchInput.value) batchInput.value.value = ''
}

async function onBatchFiles(event: Event) {
  const input = event.target as HTMLInputElement
  batchFiles.value = Array.from(input.files ?? [])
  batchEntries.value = []
  batchSelected.value = new Set()
  if (!batchFiles.value.length) return
  batchPreviewing.value = true
  try {
    const data = await previewImportFiles(batchFiles.value)
    batchEntries.value = data.entries
    // Duplicates and unreadable files are listed but not imported by default.
    batchSelected.value = new Set(
      data.entries.filter((entry) => !entry.error && !entry.duplicate).map((entry) => entry.index),
    )
    if (!data.entries.length) {
      resetBatchImport()
      emit('notice', 'info', 'No song files found in this upload')
    }
  } catch (e: unknown) {
    resetBatchImport()
    emit('notice', 'error', e instanceof Error ? e.message : 'Could not read the files')
  } finally {
    batchPreviewing.value = false
  }
}

function toggleBatchEntry(index: number) {
  const next = new Set(batchSelected.value)
  if (next.has(index)) next.delete(index)
  else next.add(index)
  batchSelected.value = next
}

async function doBatchImport() {
  if (!batchFiles.value.length || !batchSelected.value.size) return
  batchImporting.value = true
  try {
    const selected = Array.from(batchSelected.value).sort((a, b) => a - b)
    const result = await importFiles(batchFiles.value, selected)
    const count = result.imported.length
    const skipped = result.skipped.length
    resetBatchImport()
    emit(
      'imported',
      `Imported ${count} song${count === 1 ? '' : 's'}` +
        (skipped ? `, skipped ${skipped} unreadable` : ''),
    )
  } catch (e: unknown) {
    emit('notice', 'error', e instanceof Error ? e.message : 'Import failed')
  } finally {
    batchImporting.value = false
  }
}
</script>

<template>
  <div class="bulk-import">
    <textarea
      v-model="bulkText"
      class="bulk-textarea"
      placeholder="Paste multiple ChordPro songs separated by ---"
      rows="8"
    ></textarea>
    <button @click="doBulkImport" class="btn-primary" :disabled="bulkImporting">
      {{ bulkImporting ? 'Importing...' : 'Bulk Import' }}
    </button>

    <div class="batch-files">
      <label class="btn-secondary batch-file-label">
        Choose files or a .zip
        <input
          ref="batchInput"
          class="batch-file-input"
          type="file"
          multiple
          accept=".cho,.crd,.pro,.chordpro,.txt,.zip"
          @change="onBatchFiles"
        />
      </label>
      <span class="batch-hint">
        {{
          batchPreviewing
            ? 'Reading files...'
            : 'ChordPro or chords-over-lyrics text, as files or one .zip'
        }}
      </span>
    </div>

    <div v-if="batchEntries.length" class="batch-preview">
      <table class="batch-table">
        <thead>
          <tr>
            <th></th>
            <th>Title</th>
            <th>Artist</th>
            <th>File</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="entry in batchEntries"
            :key="entry.index"
            :class="{ 'batch-row-error': entry.error }"
          >
            <td>
              <input
                type="checkbox"
                :checked="batchSelected.has(entry.index)"
                :disabled="!!entry.error"
                @change="toggleBatchEntry(entry.index)"
              />
            </td>
            <td>
              <strong>{{ entry.title }}</strong>
              <span v-if="entry.duplicate" class="badge batch-badge">duplicate</span>
              <span v-if="entry.error" class="batch-error">{{ entry.error }}</span>
            </td>
            <td>{{ entry.artist }}</td>
            <td class="batch-file">{{ entry.filename }}</td>
          </tr>
        </tbody>
      </table>
      <button
        @click="doBatchImport"
        class="btn-primary"
        :disabled="batchImporting || !batchSelected.size"
      >
        {{
          batchImporting
            ? 'Importing...'
            : `Import ${batchSelected.size} song${batchSelected.size === 1 ? '' : 's'}`
        }}
      </button>
    </div>

    <h3 class="bulk-heading">Guitar Pro collection</h3>
    <GuitarProImport
      @imported="(message) => $emit('imported', message)"
      @failed="(message) => $emit('notice', 'error', message)"
    />
  </div>
</template>

<style scoped>
.bulk-import {
  margin-bottom: 1rem;
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}
.bulk-textarea {
  width: 100%;
  padding: 0.5rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 4px;
  color: var(--text);
  font-family: monospace;
  font-size: 0.85rem;
  resize: vertical;
}
.batch-files {
  display: flex;
  align-items: center;
  gap: 0.75rem;
  flex-wrap: wrap;
}
.batch-file-label {
  display: inline-block;
}
.batch-file-input {
  display: none;
}
.batch-hint {
  font-size: 0.85rem;
  opacity: 0.7;
}
.batch-preview {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}
.batch-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.9rem;
}
.batch-table th,
.batch-table td {
  padding: 0.35rem 0.5rem;
  border-bottom: 1px solid var(--border);
  text-align: left;
}
.batch-table th {
  font-weight: 500;
  opacity: 0.7;
}
.batch-file {
  font-size: 0.8rem;
  opacity: 0.7;
}
.batch-badge {
  margin-left: 0.5rem;
}
.batch-row-error td {
  background: rgba(224, 82, 82, 0.06);
}
.batch-error {
  display: block;
  color: #e05252;
  font-size: 0.8rem;
}
.bulk-heading {
  margin: 0.5rem 0 0;
  font-size: 1rem;
}
.btn-primary {
  padding: 0.5rem 1rem;
  background: var(--accent);
  color: #fff;
  border: none;
  border-radius: 4px;
  cursor: pointer;
}
.btn-secondary {
  padding: 0.5rem 1rem;
  background: var(--surface);
  border: 1px solid var(--border);
  color: var(--text);
  border-radius: 4px;
  cursor: pointer;
}
.btn-secondary:hover {
  border-color: var(--accent);
}
.badge {
  font-size: 0.75rem;
  padding: 0.15rem 0.4rem;
  background: var(--hover);
  border-radius: 3px;
  color: var(--text-muted);
}
</style>
