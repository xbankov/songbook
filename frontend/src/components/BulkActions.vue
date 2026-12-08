<script setup lang="ts">
import { apiDownload, downloadFile, openFile } from '../api/client'

const props = defineProps<{
  selectedIds: string[]
  allSelected: boolean
}>()

const emit = defineEmits<{
  'toggle-all': []
  notice: [type: 'success' | 'error', message: string]
}>()

function selectionBody(): RequestInit {
  return {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ids: props.selectedIds }),
  }
}

async function exportSelected() {
  if (!props.selectedIds.length) return
  try {
    await downloadFile('/api/songs/export/selected', 'selected.cho', selectionBody())
    emit('notice', 'success', `Exported ${props.selectedIds.length} songs`)
  } catch (e: unknown) {
    emit('notice', 'error', e instanceof Error ? e.message : 'Export failed')
  }
}

async function printSelected() {
  if (!props.selectedIds.length) return
  try {
    await openFile('/api/export/selected/pdf', selectionBody())
  } catch (e: unknown) {
    emit('notice', 'error', e instanceof Error ? e.message : 'Could not open PDF')
  }
}

async function bulkExport(format: string) {
  try {
    const blob = await apiDownload(`/api/songs/export/bulk?format=${format}`)
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `songs.${format}`
    a.click()
    URL.revokeObjectURL(url)
    emit('notice', 'success', `Exported ${format}`)
  } catch (e: unknown) {
    emit('notice', 'error', e instanceof Error ? e.message : 'Export failed')
  }
}
</script>

<template>
  <!-- No wrapper element: the controls sit in the page's toolbar row. -->
  <label class="select-all">
    <input type="checkbox" :checked="allSelected" @change="$emit('toggle-all')" />
    Select all
  </label>
  <button :disabled="!selectedIds.length" @click="printSelected" class="btn-secondary">
    Print selected ({{ selectedIds.length }})
  </button>
  <button :disabled="!selectedIds.length" @click="exportSelected" class="btn-secondary">
    Export selected
  </button>
  <!-- The page's own toolbar buttons go between the selection and library exports. -->
  <slot />
  <button @click="bulkExport('chordpro')" class="btn-secondary" title="Export all as ChordPro">
    Export
  </button>
</template>

<style scoped>
.select-all {
  display: flex;
  align-items: center;
  gap: 0.25rem;
  font-size: 0.8rem;
  color: var(--text-muted);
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
.btn-secondary:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>
