<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  importGuitarPro,
  previewGuitarProImport,
  type TabImportEntry,
  type TabImportStatus,
} from '../api/songs'

const emit = defineEmits<{
  imported: [message: string]
  failed: [message: string]
}>()

const input = ref<HTMLInputElement | null>(null)
const files = ref<File[]>([])
const entries = ref<TabImportEntry[]>([])
const selected = ref<Set<number>>(new Set())
const previewing = ref(false)
const importing = ref(false)

const STATUS_LABELS: Record<TabImportStatus, string> = {
  new: 'new song',
  matched: 'adds to song',
  duplicate: 'already attached',
  unreadable: 'unreadable',
  rejected: 'rejected',
}

const importable = (entry: TabImportEntry) =>
  entry.status === 'new' || entry.status === 'matched'

const counts = computed(() => {
  const result: Record<TabImportStatus, number> = {
    new: 0,
    matched: 0,
    duplicate: 0,
    unreadable: 0,
    rejected: 0,
  }
  entries.value.forEach((entry) => result[entry.status]++)
  return result
})

function reset() {
  files.value = []
  entries.value = []
  selected.value = new Set()
  if (input.value) input.value.value = ''
}

async function onFiles(event: Event) {
  const target = event.target as HTMLInputElement
  files.value = Array.from(target.files ?? [])
  entries.value = []
  selected.value = new Set()
  if (!files.value.length) return
  previewing.value = true
  try {
    const data = await previewGuitarProImport(files.value)
    entries.value = data.entries
    selected.value = new Set(data.entries.filter(importable).map((e) => e.index))
    if (!data.entries.length) {
      reset()
      emit('failed', 'No Guitar Pro files found in this upload')
    }
  } catch (e: unknown) {
    reset()
    emit('failed', e instanceof Error ? e.message : 'Could not read the files')
  } finally {
    previewing.value = false
  }
}

function toggle(index: number) {
  const next = new Set(selected.value)
  if (next.has(index)) next.delete(index)
  else next.add(index)
  selected.value = next
}

function plural(count: number, word: string) {
  return `${count} ${word}${count === 1 ? '' : 's'}`
}

async function doImport() {
  if (!files.value.length || !selected.value.size) return
  importing.value = true
  try {
    const chosen = Array.from(selected.value).sort((a, b) => a - b)
    const result = await importGuitarPro(files.value, chosen)
    const created = result.imported.filter((item) => item.new_song).length
    const attached = result.imported.filter((item) => item.existing_song).length
    let message =
      `Imported ${plural(result.imported.length, 'tab')}: ` +
      `${plural(created, 'new song')}, ${attached} added to existing songs`
    if (result.skipped.length) message += `, skipped ${result.skipped.length}`
    reset()
    emit('imported', message)
  } catch (e: unknown) {
    emit('failed', e instanceof Error ? e.message : 'Import failed')
  } finally {
    importing.value = false
  }
}
</script>

<template>
  <div class="gp-import">
    <div class="gp-files">
      <label class="btn-secondary gp-file-label">
        Choose Guitar Pro files or a .zip
        <input
          ref="input"
          class="gp-file-input"
          type="file"
          multiple
          accept=".gp3,.gp4,.gp5,.gpx,.gp,.zip"
          @change="onFiles"
        />
      </label>
      <span class="gp-hint">
        {{
          previewing
            ? 'Reading files...'
            : 'One song per file, matched by title and artist'
        }}
      </span>
    </div>

    <div v-if="entries.length" class="gp-preview">
      <p class="gp-summary">
        {{ counts.new }} new, {{ counts.matched }} matched,
        {{ counts.duplicate }} duplicate, {{ counts.unreadable }} unreadable<template
          v-if="counts.rejected"
          >, {{ counts.rejected }} rejected</template
        >
      </p>
      <table class="gp-table">
        <thead>
          <tr>
            <th></th>
            <th>Title</th>
            <th>Artist</th>
            <th>Result</th>
            <th>File</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="entry in entries"
            :key="entry.index"
            :class="{ 'gp-row-error': entry.error }"
          >
            <td>
              <input
                type="checkbox"
                :aria-label="`Import ${entry.filename}`"
                :checked="selected.has(entry.index)"
                :disabled="!importable(entry)"
                @change="toggle(entry.index)"
              />
            </td>
            <td>
              <strong>{{ entry.title }}</strong>
              <span v-if="entry.error" class="gp-error">{{ entry.error }}</span>
            </td>
            <td>{{ entry.artist }}</td>
            <td>
              <span class="badge gp-status" :class="`gp-status-${entry.status}`">
                {{ STATUS_LABELS[entry.status] }}
              </span>
            </td>
            <td class="gp-file">{{ entry.filename }}</td>
          </tr>
        </tbody>
      </table>
      <button
        class="btn-primary"
        :disabled="importing || !selected.size"
        @click="doImport"
      >
        {{ importing ? 'Importing...' : `Import ${plural(selected.size, 'tab')}` }}
      </button>
    </div>
  </div>
</template>

<style scoped>
.gp-import {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}
.gp-files {
  display: flex;
  align-items: center;
  gap: 0.75rem;
  flex-wrap: wrap;
}
.gp-file-label {
  display: inline-block;
}
.gp-file-input {
  display: none;
}
.gp-hint,
.gp-summary {
  font-size: 0.85rem;
  opacity: 0.7;
  margin: 0;
}
.gp-preview {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}
.gp-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.9rem;
}
.gp-table th,
.gp-table td {
  padding: 0.35rem 0.5rem;
  border-bottom: 1px solid var(--border);
  text-align: left;
}
.gp-table th {
  font-weight: 500;
  opacity: 0.7;
}
.gp-file {
  font-size: 0.8rem;
  opacity: 0.7;
  overflow-wrap: anywhere;
}
.badge {
  font-size: 0.7rem;
  padding: 0.15rem 0.35rem;
  background: var(--hover);
  border-radius: 3px;
  color: var(--accent);
  white-space: nowrap;
}
.gp-status-unreadable,
.gp-status-rejected {
  color: #e05252;
}
.gp-row-error td {
  background: rgba(224, 82, 82, 0.06);
}
.gp-error {
  display: block;
  color: #e05252;
  font-size: 0.8rem;
}
</style>
