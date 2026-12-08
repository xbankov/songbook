<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useSongStore } from '../stores/songs'
import { importFiles, previewImportFiles, type BatchEntry } from '../api/songs'
import { apiGet } from '../api/client'
import AppNotice from '../components/AppNotice.vue'
import BulkActions from '../components/BulkActions.vue'
import GuitarProImport from '../components/GuitarProImport.vue'
import LibraryFilters from '../components/LibraryFilters.vue'
import SongCard from '../components/SongCard.vue'
import { LIBRARY_PAGE_SIZE, useLibraryQuery } from '../composables/useLibraryQuery'
import { useSongSelection } from '../composables/useSongSelection'

const router = useRouter()
const store = useSongStore()
const query = useLibraryQuery()
const { letter, page, totalPages, pageNumbers, fetchPage, showFirstPage, goToPage, setLetter } =
  query

const { selected, selectedIds, allSelected, toggle, deselect, toggleAll } = useSongSelection(() =>
  store.songs.map((song) => song.id),
)

const notice = ref<{ type: 'info' | 'success' | 'error'; message: string } | null>(null)

function showNotice(type: 'info' | 'success' | 'error', message: string) {
  // Do not let a later success hide an outstanding error from another action.
  if (type !== 'error' && notice.value?.type === 'error') return
  notice.value = { type, message }
}

const importUrl = ref('')
const showImport = ref(false)
const showBulkImport = ref(false)
const bulkText = ref('')
const bulkImporting = ref(false)
const batchInput = ref<HTMLInputElement | null>(null)
const batchFiles = ref<File[]>([])
const batchEntries = ref<BatchEntry[]>([])
const batchSelected = ref<Set<number>>(new Set())
const batchPreviewing = ref(false)
const batchImporting = ref(false)
const showSearchImport = ref(false)
const searchQuery = ref('')
const searchResults = ref<SearchResult[]>([])
const searchSort = ref<'best' | 'votes' | 'newest'>('best')
const searching = ref(false)
const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'.split('')

interface SearchResult {
  title: string
  artist: string
  url: string
  source: string
  type: string
  type_label?: string | null
  rating: number
  votes: number
  version?: number | null
  version_count?: number | null
  version_description?: string | null
  key?: string | null
  difficulty?: string | null
  updated?: string | null
  verified?: boolean
}

// The server returns the best-weighted order; the other two sorts are local.
const sortedSearchResults = computed(() => {
  const results = [...searchResults.value]
  if (searchSort.value === 'votes') {
    return results.sort((a, b) => b.votes - a.votes || b.rating - a.rating)
  }
  if (searchSort.value === 'newest') {
    return results.sort((a, b) => (b.updated ?? '').localeCompare(a.updated ?? ''))
  }
  return results
})

onMounted(fetchPage)

async function doImport() {
  if (!importUrl.value) return
  try {
    const song = await store.importSong(importUrl.value)
    router.push(`/songs/${song.id}?imported=1`)
  } catch (e: unknown) {
    showNotice('error', e instanceof Error ? e.message : 'Import failed')
  }
}

async function removeSong(id: string) {
  if (!confirm('Delete this song?')) return
  try {
    await store.deleteSong(id)
    deselect(id)
    showNotice('success', 'Song deleted')
    await fetchPage()
  } catch (e: unknown) {
    showNotice('error', e instanceof Error ? e.message : 'Delete failed')
  }
}

async function doBulkImport() {
  if (!bulkText.value.trim()) return
  bulkImporting.value = true
  try {
    const imported = await store.bulkImport(bulkText.value)
    bulkText.value = ''
    showBulkImport.value = false
    showNotice('success', `Imported ${imported.length} song${imported.length === 1 ? '' : 's'}`)
    await showFirstPage()
  } catch (e: unknown) {
    showNotice('error', e instanceof Error ? e.message : 'Bulk import failed')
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
      showNotice('info', 'No song files found in this upload')
    }
  } catch (e: unknown) {
    resetBatchImport()
    showNotice('error', e instanceof Error ? e.message : 'Could not read the files')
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
    showNotice(
      'success',
      `Imported ${count} song${count === 1 ? '' : 's'}` +
        (skipped ? `, skipped ${skipped} unreadable` : ''),
    )
    await showFirstPage()
  } catch (e: unknown) {
    showNotice('error', e instanceof Error ? e.message : 'Import failed')
  } finally {
    batchImporting.value = false
  }
}

async function onGuitarProImported(message: string) {
  showNotice('success', message)
  await showFirstPage()
}

async function doSearchImport() {
  if (!searchQuery.value.trim()) return
  searching.value = true
  try {
    const data = await apiGet<{ results: SearchResult[] }>('/api/search', { q: searchQuery.value })
    searchResults.value = data.results
  } catch {
    searchResults.value = []
  } finally {
    searching.value = false
  }
}

async function importSearchResult(url: string) {
  try {
    // Same import as "Import URL": keeps capo, key, and the source link.
    const song = await store.importSong(url)
    router.push(`/songs/${song.id}?imported=1`)
  } catch (e: unknown) {
    showNotice('error', e instanceof Error ? e.message : 'Import failed')
  }
}
</script>

<template>
  <div class="songs-page">
    <div class="toolbar">
      <LibraryFilters :query="query" />
      <BulkActions
        :selected-ids="selectedIds"
        :all-selected="allSelected"
        @toggle-all="toggleAll"
        @notice="showNotice"
      >
        <button @click="showImport = !showImport" class="btn-secondary">Import URL</button>
        <button @click="showSearchImport = !showSearchImport" class="btn-secondary">Search</button>
        <button @click="showBulkImport = !showBulkImport" class="btn-secondary">Bulk</button>
      </BulkActions>
    </div>

    <div class="alphabet">
      <button
        v-for="l in alphabet"
        :key="l"
        :class="{ active: letter === l }"
        @click="setLetter(l)"
      >
        {{ l }}
      </button>
      <button :class="{ active: letter === '#' }" @click="setLetter('#')">#</button>
    </div>

    <AppNotice v-if="notice" :type="notice.type" :message="notice.message" />

    <div v-if="showImport" class="import-bar">
      <input
        v-model="importUrl"
        placeholder="Ultimate Guitar, supermusic.sk or pisnicky-akordy.cz URL..."
        class="search-input"
      />
      <button @click="doImport" class="btn-primary">Import Song</button>
    </div>

    <div v-if="showSearchImport" class="search-import">
      <div class="search-bar">
        <input
          v-model="searchQuery"
          placeholder="Search for songs to import..."
          class="search-input"
          @keyup.enter="doSearchImport"
        />
        <button @click="doSearchImport" class="btn-primary" :disabled="searching">
          {{ searching ? 'Searching...' : 'Search' }}
        </button>
        <select
          v-model="searchSort"
          class="search-input sort-select"
          aria-label="Sort search results"
        >
          <option value="best">Best</option>
          <option value="votes">Most votes</option>
          <option value="newest">Newest</option>
        </select>
      </div>
      <div v-if="searchResults.length" class="search-results">
        <div v-for="(r, index) in sortedSearchResults" :key="r.url" class="search-result">
          <div class="result-info">
            <div class="result-title">
              <strong>{{ r.title }}</strong> — {{ r.artist }}
              <span v-if="searchSort === 'best' && index === 0" class="badge badge-best">Best</span>
            </div>
            <div class="result-meta">
              <span class="badge">{{ r.type_label || r.type }}</span>
              <span v-if="r.version != null">
                v{{ r.version
                }}<template v-if="r.version_count"> of {{ r.version_count }}</template>
              </span>
              <span>{{ r.rating.toFixed(1) }}★ ({{ r.votes.toLocaleString() }} votes)</span>
              <span v-if="r.key">Key {{ r.key }}</span>
              <span v-if="r.difficulty">{{ r.difficulty }}</span>
              <span v-if="r.updated">updated {{ r.updated.slice(0, 4) }}</span>
              <span v-if="r.verified" class="verified">verified</span>
            </div>
          </div>
          <div class="result-actions">
            <a :href="r.url" target="_blank" rel="noopener noreferrer" class="source-link">
              Source: {{ r.source === 'ultimate-guitar' ? 'Ultimate Guitar' : r.source }}
            </a>
            <button @click="importSearchResult(r.url)" class="btn-sm">Import</button>
          </div>
        </div>
      </div>
    </div>

    <div v-if="showBulkImport" class="bulk-import">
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
        @imported="onGuitarProImported"
        @failed="(message) => showNotice('error', message)"
      />
    </div>

    <div v-if="store.loading" class="loading">Loading...</div>
    <div v-else-if="store.error" class="error">{{ store.error }}</div>
    <div v-else-if="store.songs.length === 0" class="empty">
      No songs yet. Add one or import from Ultimate Guitar!
    </div>

    <div v-else class="song-list">
      <SongCard
        v-for="song in store.songs"
        :key="song.id"
        :song="song"
        :selected="selected.has(song.id)"
        @toggle-select="toggle(song.id)"
        @remove="removeSong(song.id)"
      />
    </div>

    <div v-if="store.total" class="pagination">
      <template v-if="store.total > LIBRARY_PAGE_SIZE">
        <button :disabled="store.loading || page === 1" @click="goToPage(page - 1)">
          Previous
        </button>
        <button
          v-for="p in pageNumbers"
          :key="p"
          :disabled="store.loading"
          :class="{ active: p === page }"
          @click="goToPage(p)"
        >
          {{ p }}
        </button>
        <button :disabled="store.loading || page === totalPages" @click="goToPage(page + 1)">
          Next
        </button>
      </template>
      <span class="page-info">{{ store.total }} songs</span>
    </div>
  </div>
</template>

<style scoped>
.toolbar {
  display: flex;
  gap: 0.5rem;
  margin-bottom: 1rem;
  flex-wrap: wrap;
}
.alphabet {
  display: flex;
  flex-wrap: wrap;
  gap: 0.2rem;
  margin-bottom: 1rem;
}
.alphabet button {
  min-width: 1.6rem;
  padding: 0.2rem 0.35rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 3px;
  color: var(--text-muted);
  font-size: 0.75rem;
  cursor: pointer;
}
.alphabet button.active {
  background: var(--accent);
  border-color: var(--accent);
  color: #000;
}
.search-input {
  flex: 1;
  min-width: 150px;
  padding: 0.5rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 4px;
  color: var(--text);
  font-size: 0.9rem;
}
.search-input:focus {
  outline: none;
  border-color: var(--accent);
}
.import-bar {
  display: flex;
  gap: 0.5rem;
  margin-bottom: 1rem;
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
.search-import {
  margin-bottom: 1rem;
}
.search-bar {
  display: flex;
  gap: 0.5rem;
  margin-bottom: 0.5rem;
}
.search-results {
  max-height: 300px;
  overflow-y: auto;
  border: 1px solid var(--border);
  border-radius: 4px;
  background: var(--surface);
}
.search-result {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 0.75rem;
  padding: 0.5rem 0.75rem;
  border-bottom: 1px solid var(--border);
  font-size: 0.85rem;
}
.search-result:last-child {
  border-bottom: none;
}
.result-info {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
  min-width: 0;
}
.result-title {
  display: flex;
  align-items: center;
  gap: 0.4rem;
  flex-wrap: wrap;
}
.result-meta {
  display: flex;
  align-items: center;
  gap: 0.45rem;
  flex-wrap: wrap;
  color: var(--text-muted);
  font-size: 0.78rem;
}
.result-actions {
  display: flex;
  align-items: center;
  gap: 0.6rem;
  flex-shrink: 0;
}
.source-link {
  color: var(--accent);
  font-size: 0.75rem;
  text-decoration: none;
}
.source-link:hover {
  text-decoration: underline;
}
.badge {
  font-size: 0.7rem;
  padding: 0.15rem 0.35rem;
  background: var(--hover);
  border-radius: 3px;
  color: var(--accent);
}
.badge-best {
  background: var(--accent);
  color: #000;
}
.verified {
  color: #2e8b57;
}
.sort-select {
  flex: 0 0 auto;
  min-width: 110px;
}
.btn-sm {
  padding: 0.25rem 0.5rem;
  background: var(--accent);
  color: #fff;
  border: none;
  border-radius: 3px;
  cursor: pointer;
  font-size: 0.8rem;
}
.pagination {
  display: flex;
  align-items: center;
  gap: 0.3rem;
  margin-top: 1rem;
  flex-wrap: wrap;
}
.pagination button {
  min-width: 2rem;
  padding: 0.3rem 0.5rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 4px;
  color: var(--text);
  font-size: 0.8rem;
  cursor: pointer;
}
.pagination button.active {
  background: var(--accent);
  border-color: var(--accent);
  color: #000;
}
.pagination button:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}
.page-info {
  margin-left: 0.5rem;
  color: var(--text-muted);
  font-size: 0.8rem;
}
.loading,
.empty,
.error {
  text-align: center;
  padding: 2rem;
  color: var(--text-muted);
}
.error {
  color: #e74c3c;
}
.song-list {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}
.badge {
  font-size: 0.75rem;
  padding: 0.15rem 0.4rem;
  background: var(--hover);
  border-radius: 3px;
  color: var(--text-muted);
}
</style>
