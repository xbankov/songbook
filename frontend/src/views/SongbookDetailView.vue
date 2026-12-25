<script setup lang="ts">
import { ref, onMounted, computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useSongbookStore } from '../stores/songbooks'
import { useSongStore } from '../stores/songs'
import SongDisplay from '../components/SongDisplay.vue'
import AppNotice from '../components/AppNotice.vue'
import DeleteButton from '../components/DeleteButton.vue'
import { confirmAction } from '../composables/useConfirmDialog'
import SongbookCoverImage from '../components/SongbookCoverImage.vue'
import SongbookPrintPanel from '../components/SongbookPrintPanel.vue'
import { downloadFile, openFile } from '../api/client'
import { capoShapeShift } from '../utils/chords'
import type { SongbookEntryResponse, SongbookUpdate } from '../api/songbooks'

const route = useRoute()
const router = useRouter()
const store = useSongbookStore()
const songStore = useSongStore()

const addSongId = ref('')
const expandedEntry = ref<string | null>(null)
const error = ref('')
const editing = ref(false)
const coverBusy = ref(false)
const showPrintSettings = ref(false)
const editName = ref('')
const editSubtitle = ref('')
const editDesc = ref('')
const editAuthor = ref('')
const editDate = ref('')
const editGenre = ref('')
const editDifficulty = ref('')
const pendingEntries = ref<Record<string, boolean>>({})

onMounted(async () => {
  try {
    await Promise.all([store.fetchSongbook(route.params.id as string), songStore.fetchSongs()])
  } catch (e: unknown) {
    error.value = e instanceof Error ? e.message : 'Failed to load songbook'
  }
})

const songbook = computed(() => store.current)

const metadataLine = computed(() => {
  const book = songbook.value
  if (!book) return []
  return [
    book.author && `Author: ${book.author}`,
    book.date && `Date: ${book.date}`,
    book.genre && `Genre: ${book.genre}`,
    book.difficulty && `Difficulty: ${book.difficulty}`,
  ].filter(Boolean) as string[]
})

async function addSong() {
  if (!addSongId.value) return
  error.value = ''
  try {
    await store.addSong(route.params.id as string, addSongId.value)
    addSongId.value = ''
  } catch (e: unknown) {
    error.value = e instanceof Error ? e.message : 'Could not add song'
  }
}

async function removeEntry(entryId: string) {
  error.value = ''
  try {
    await store.removeSong(route.params.id as string, entryId)
  } catch (e: unknown) {
    error.value = e instanceof Error ? e.message : 'Could not remove song'
  }
}

function toggleExpand(entryId: string) {
  expandedEntry.value = expandedEntry.value === entryId ? null : entryId
}

function startEdit() {
  if (!songbook.value) return
  editName.value = songbook.value.name
  editSubtitle.value = songbook.value.subtitle || ''
  editDesc.value = songbook.value.description || ''
  editAuthor.value = songbook.value.author || ''
  editDate.value = songbook.value.date || ''
  editGenre.value = songbook.value.genre || ''
  editDifficulty.value = songbook.value.difficulty || ''
  editing.value = true
}

async function saveEdit() {
  if (!songbook.value || !editName.value.trim()) return
  error.value = ''
  const book = songbook.value
  const data: SongbookUpdate = {}
  if (editName.value.trim() !== book.name) {
    data.name = editName.value.trim()
  }
  if (editDesc.value !== (book.description || '')) {
    data.description = editDesc.value
  }
  // Blank text clears a metadata field (sent as null).
  const metadata = [
    ['subtitle', editSubtitle.value.trim(), book.subtitle],
    ['author', editAuthor.value.trim(), book.author],
    ['date', editDate.value, book.date],
    ['genre', editGenre.value.trim(), book.genre],
    ['difficulty', editDifficulty.value.trim(), book.difficulty],
  ] as const
  for (const [field, value, current] of metadata) {
    if (value !== (current || '')) data[field] = value || null
  }
  try {
    if (Object.keys(data).length) {
      await store.updateSongbook(route.params.id as string, data)
    }
    // An upload started during the save may still fail; keep its error visible.
    if (!coverBusy.value) editing.value = false
  } catch (e: unknown) {
    error.value = e instanceof Error ? e.message : 'Could not update songbook'
  }
}

async function deleteBook() {
  if (!songbook.value) return
  const { id, name } = songbook.value
  error.value = ''
  const deleted = await confirmAction({
    title: `Delete “${name}”?`,
    message: 'The songs in it stay in your library. This cannot be undone.',
    confirmLabel: 'Delete',
    danger: true,
    action: () => store.deleteSongbook(id),
  })
  // The user may have left the page while the songbook was being deleted.
  if (deleted && route.params.id === id) await router.push('/songbooks')
}

async function moveEntry(entry: SongbookEntryResponse, direction: number) {
  if (!songbook.value || pendingEntries.value[entry.id]) return
  const entries = [...songbook.value.entries].sort((a, b) => a.sort_order - b.sort_order)
  const index = entries.findIndex((item) => item.id === entry.id)
  const target = index + direction
  if (index < 0 || target < 0 || target >= entries.length) return
  const ids = entries.map((item) => item.id)
  ;[ids[index], ids[target]] = [ids[target], ids[index]]
  error.value = ''
  pendingEntries.value[entry.id] = true
  try {
    await store.reorderEntries(route.params.id as string, ids)
  } catch (e: unknown) {
    error.value = e instanceof Error ? e.message : 'Could not reorder'
  } finally {
    pendingEntries.value[entry.id] = false
  }
}

async function changeTranspose(entry: SongbookEntryResponse, delta: number) {
  if (pendingEntries.value[entry.id]) return
  const current = songbook.value?.entries.find((item) => item.id === entry.id) || entry
  error.value = ''
  pendingEntries.value[entry.id] = true
  try {
    await store.updateEntry(route.params.id as string, entry.id, {
      transpose: Math.max(-11, Math.min(11, current.transpose + delta)),
    })
  } catch (e: unknown) {
    error.value = e instanceof Error ? e.message : 'Could not transpose'
  } finally {
    pendingEntries.value[entry.id] = false
  }
}

const capoPositions = Array.from({ length: 12 }, (_, fret) => fret)

/** The capo the entry is played with: its own, else the song's. */
function entryCapo(entry: SongbookEntryResponse): number {
  return entry.capo ?? entry.song?.capo ?? 0
}

async function changeCapo(entry: SongbookEntryResponse, select: HTMLSelectElement) {
  if (pendingEntries.value[entry.id]) return
  error.value = ''
  pendingEntries.value[entry.id] = true
  try {
    // "song" resets the entry to follow the song's own capo.
    await store.updateEntry(route.params.id as string, entry.id, {
      capo: select.value === 'song' ? null : Number(select.value),
    })
  } catch (e: unknown) {
    // The saved capo did not change, so show it again instead of the choice.
    select.value = String(entry.capo ?? 'song')
    error.value = e instanceof Error ? e.message : 'Could not change capo'
  } finally {
    pendingEntries.value[entry.id] = false
  }
}

async function toggleEntryColumns(entry: SongbookEntryResponse) {
  if (pendingEntries.value[entry.id]) return
  const current = songbook.value?.entries.find((item) => item.id === entry.id) || entry
  error.value = ''
  pendingEntries.value[entry.id] = true
  try {
    await store.updateEntry(route.params.id as string, entry.id, {
      double_column: current.double_column ? 0 : 1,
    })
  } catch (e: unknown) {
    error.value = e instanceof Error ? e.message : 'Could not change columns'
  } finally {
    pendingEntries.value[entry.id] = false
  }
}

async function printSongbook() {
  error.value = ''
  try {
    await openFile(`/api/export/songbook/${route.params.id}/pdf`)
  } catch (e: unknown) {
    error.value = e instanceof Error ? e.message : 'Could not open PDF'
  }
}

async function downloadChordPro() {
  if (!songbook.value) return
  error.value = ''
  try {
    await downloadFile(
      `/api/export/songbook/${route.params.id}/chordpro`,
      `${songbook.value.name}.cho`,
    )
  } catch (e: unknown) {
    error.value = e instanceof Error ? e.message : 'Could not download ChordPro'
  }
}
</script>

<template>
  <AppNotice v-if="error" type="error" :message="error" />

  <div v-if="store.loading" class="loading">Loading...</div>
  <!-- A failed load already shows its own message above. -->
  <div v-else-if="!songbook && !error" class="error">Songbook not found</div>
  <template v-else-if="songbook">
    <AppNotice
      v-if="store.currentFromDevice"
      class="device-copy-notice"
      message="You are offline. This is the copy saved on this device, so recent changes may be missing."
    />
    <div class="header">
      <div>
        <h1>{{ songbook.name }}</h1>
        <p v-if="songbook.subtitle" class="subtitle">{{ songbook.subtitle }}</p>
        <p v-if="songbook.description" class="desc">{{ songbook.description }}</p>
        <p v-if="metadataLine.length" class="book-meta">
          <span v-for="item in metadataLine" :key="item">{{ item }}</span>
        </p>
      </div>
      <div class="actions">
        <button @click="printSongbook" class="btn-secondary">Print PDF</button>
        <button
          @click="showPrintSettings = !showPrintSettings"
          :class="['btn-secondary', { active: showPrintSettings }]"
          :aria-expanded="showPrintSettings"
        >
          Print settings
        </button>
        <button @click="downloadChordPro" class="btn-secondary">ChordPro</button>
        <button @click="startEdit" class="btn-secondary">Edit</button>
        <router-link to="/songbooks" class="btn-secondary">Back</router-link>
        <DeleteButton :label="`Delete ${songbook.name}`" @click="deleteBook" />
      </div>
    </div>

    <div v-if="editing" class="edit-book">
      <input v-model="editName" class="input" placeholder="Songbook name" />
      <input
        v-model="editSubtitle"
        class="input"
        maxlength="512"
        placeholder="Subtitle"
        aria-label="Subtitle"
      />
      <input v-model="editDesc" class="input" placeholder="Description" />
      <input v-model="editAuthor" class="input" placeholder="Author" aria-label="Author" />
      <input v-model="editDate" class="input" type="date" aria-label="Date" />
      <input v-model="editGenre" class="input" placeholder="Genre" aria-label="Genre" />
      <input
        v-model="editDifficulty"
        class="input"
        placeholder="Difficulty"
        aria-label="Difficulty"
      />
      <button @click="saveEdit" class="btn-primary" :disabled="coverBusy">Save</button>
      <button @click="editing = false" class="btn-secondary" :disabled="coverBusy">Cancel</button>
    </div>

    <SongbookCoverImage
      v-if="editing"
      v-model:busy="coverBusy"
      :songbook-id="songbook.id"
      :has-image="songbook.has_cover_image"
    />

    <SongbookPrintPanel
      v-if="showPrintSettings"
      :songbook-id="songbook.id"
      :songbook-name="songbook.name"
      :settings="songbook.print_settings"
    />

    <div class="add-song">
      <select v-model="addSongId" class="input">
        <option value="" disabled>Select a song...</option>
        <option v-for="s in songStore.songs" :key="s.id" :value="s.id">
          {{ s.title }} — {{ s.artist }}
        </option>
      </select>
      <button @click="addSong" class="btn-primary">Add</button>
    </div>

    <div v-if="songbook.entries.length === 0" class="empty">
      No songs in this songbook. Add some!
    </div>

    <div v-else class="entries">
      <div v-for="(entry, index) in songbook.entries" :key="entry.id" class="entry">
        <div class="entry-main" @click="toggleExpand(entry.id)">
          <div class="entry-info">
            <span class="entry-order">{{ index + 1 }}.</span>
            <router-link :to="`/songs/${entry.song_id}`" class="entry-title" @click.stop>
              {{ entry.song?.title || 'Unknown' }}
            </router-link>
            <span class="entry-artist">{{ entry.song?.artist }}</span>
          </div>
          <div class="entry-controls" @click.stop>
            <button
              :disabled="pendingEntries[entry.id]"
              @click="moveEntry(entry, -1)"
              title="Move up"
            >
              ↑
            </button>
            <button
              :disabled="pendingEntries[entry.id]"
              @click="moveEntry(entry, 1)"
              title="Move down"
            >
              ↓
            </button>
            <button
              :disabled="pendingEntries[entry.id]"
              @click="changeTranspose(entry, -1)"
              title="Transpose down"
            >
              −
            </button>
            <span class="entry-transpose"
              >{{ entry.transpose > 0 ? '+' : '' }}{{ entry.transpose }}</span
            >
            <button
              :disabled="pendingEntries[entry.id]"
              @click="changeTranspose(entry, 1)"
              title="Transpose up"
            >
              +
            </button>
            <select
              class="entry-capo"
              :value="entry.capo ?? 'song'"
              :disabled="pendingEntries[entry.id]"
              aria-label="Capo"
              title="Capo for this songbook"
              @change="changeCapo(entry, $event.target as HTMLSelectElement)"
            >
              <option value="song">Capo: song ({{ entry.song?.capo ?? 0 }})</option>
              <option v-for="fret in capoPositions" :key="fret" :value="fret">
                {{ fret ? `Capo ${fret}` : 'No capo' }}
              </option>
            </select>
            <button
              :class="['entry-columns', { active: entry.double_column }]"
              :disabled="pendingEntries[entry.id]"
              @click="toggleEntryColumns(entry)"
              title="Toggle 2 columns"
            >
              2-col
            </button>
          </div>
          <button @click.stop="removeEntry(entry.id)" class="btn-remove">×</button>
        </div>
        <div v-if="expandedEntry === entry.id" class="entry-detail">
          <SongDisplay
            v-if="entry.song"
            :chordpro="entry.song.body"
            :title="entry.song.title"
            :artist="entry.song.artist"
            :capo="entryCapo(entry)"
            :song-key="entry.song.key"
            :transpose-override="entry.transpose"
            :shape-shift="capoShapeShift(entry.song.capo, entry.capo)"
            :columns-override="entry.double_column ? 2 : 1"
            hide-settings-controls
          />
        </div>
      </div>
    </div>
  </template>
</template>

<style scoped>
.header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  margin-bottom: 1rem;
}
.header h1 {
  margin: 0;
  font-size: 1.4rem;
}
.subtitle {
  margin: 0.25rem 0 0;
}
.desc {
  margin: 0.25rem 0 0;
  color: var(--text-muted);
  font-size: 0.9rem;
}
.book-meta {
  display: flex;
  gap: 0.75rem;
  flex-wrap: wrap;
  margin: 0.25rem 0 0;
  color: var(--text-muted);
  font-size: 0.85rem;
}
.actions {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  flex-wrap: wrap;
}
.edit-book {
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
.btn-secondary.active {
  border-color: var(--accent);
  color: var(--accent);
}
.btn-primary {
  padding: 0.4rem 1rem;
  background: var(--accent);
  color: #fff;
  border: none;
  border-radius: 4px;
  cursor: pointer;
}
.add-song {
  display: flex;
  gap: 0.5rem;
  margin-bottom: 1rem;
  align-items: center;
  flex-wrap: wrap;
}
.input {
  flex: 1;
  min-width: 150px;
  padding: 0.5rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 4px;
  color: var(--text);
}
.entries {
  display: flex;
  flex-direction: column;
  gap: 0.35rem;
}
.entry {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 4px;
}
.entry-main {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0.5rem 0.75rem;
  cursor: pointer;
}
.entry-main:hover {
  border-color: var(--accent);
}
.entry-controls {
  display: flex;
  align-items: center;
  gap: 0.2rem;
  margin-left: auto;
  margin-right: 0.5rem;
}
.entry-controls button {
  min-width: 1.5rem;
  padding: 0.15rem 0.3rem;
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: 3px;
  color: var(--text-muted);
  font-size: 0.75rem;
  cursor: pointer;
}
.entry-controls button.active {
  background: var(--accent);
  border-color: var(--accent);
  color: #000;
}
.edit-book button:disabled,
.entry-controls button:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.entry-capo {
  padding: 0.15rem 0.3rem;
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: 3px;
  color: var(--text-muted);
  font-size: 0.75rem;
}
.entry-transpose {
  min-width: 1.6rem;
  text-align: center;
  color: var(--text-muted);
  font-size: 0.75rem;
}
.entry-info {
  display: flex;
  align-items: center;
  gap: 0.75rem;
}
.entry-order {
  color: var(--text-muted);
  font-size: 0.85rem;
  min-width: 2rem;
}
.entry-title {
  font-weight: 600;
  text-decoration: none;
  color: var(--text);
}
.entry-title:hover {
  color: var(--accent);
}
.entry-artist {
  color: var(--text-muted);
  font-size: 0.85rem;
}
.btn-remove {
  background: none;
  border: none;
  color: #e74c3c;
  font-size: 1.2rem;
  cursor: pointer;
}
.entry-detail {
  padding: 0.75rem;
  border-top: 1px solid var(--border);
}
.loading,
.error,
.empty {
  text-align: center;
  padding: 2rem;
  color: var(--text-muted);
}
</style>
