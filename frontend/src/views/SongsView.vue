<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useSongStore } from '../stores/songs'
import AppNotice from '../components/AppNotice.vue'
import BulkActions from '../components/BulkActions.vue'
import BulkImportPanel from '../components/BulkImportPanel.vue'
import LibraryFilters from '../components/LibraryFilters.vue'
import SearchImportPanel from '../components/SearchImportPanel.vue'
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
const showSearchImport = ref(false)
const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'.split('')

onMounted(fetchPage)

// Used by the URL bar and by search results. Keeps capo, key and the source link.
async function importSong(url: string) {
  if (!url) return
  try {
    const song = await store.importSong(url)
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

async function onImported(message: string) {
  showNotice('success', message)
  await showFirstPage()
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

    <AppNotice
      v-if="store.songsFromDevice"
      class="device-copy-notice"
      message="You are offline. This is the library saved on this device, so recent changes may be missing."
    />
    <AppNotice v-if="notice" :type="notice.type" :message="notice.message" />

    <div v-if="showImport" class="import-bar">
      <input
        v-model="importUrl"
        placeholder="Ultimate Guitar, supermusic.sk or pisnicky-akordy.cz URL..."
        class="search-input"
      />
      <button @click="importSong(importUrl)" class="btn-primary">Import Song</button>
    </div>

    <!-- Kept alive so typed text, results and file previews survive hiding a panel. -->
    <KeepAlive>
      <SearchImportPanel v-if="showSearchImport" @import="importSong" />
    </KeepAlive>

    <KeepAlive>
      <BulkImportPanel
        v-if="showBulkImport"
        @imported="onImported"
        @notice="showNotice"
        @close="showBulkImport = false"
      />
    </KeepAlive>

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
</style>
