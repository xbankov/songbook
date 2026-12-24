<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import AppNotice from '../components/AppNotice.vue'
import { ApiError } from '../api/client'
import {
  addCatalogSongToLibrary,
  listCatalogGenres,
  listTopCatalogSongs,
  type CatalogGenre,
  type DiscoverSong,
} from '../api/catalog'
import { catalogLinks } from '../utils/catalogLinks'

const IMPORT_COMMAND = 'docker compose exec backend python -m app.catalog import'

const route = useRoute()
const router = useRouter()

const genres = ref<CatalogGenre[]>([])
const songs = ref<DiscoverSong[]>([])
const loading = ref(true)
const error = ref('')
const notice = ref('')
// Catalog ids of the songs being added, so each button is disabled on its own.
const adding = ref(new Set<string>())
let songsRequestId = 0

const genre = computed(() => {
  const value = route.query.genre
  return typeof value === 'string' && value ? value : ''
})
const catalogEmpty = computed(
  () => !loading.value && !error.value && genres.value.length === 0 && songs.value.length === 0,
)

function message(e: unknown, fallback: string): string {
  return e instanceof Error ? e.message : fallback
}

async function loadSongs() {
  // A slow answer for an earlier genre must not replace the current one.
  const requestId = ++songsRequestId
  loading.value = true
  error.value = ''
  try {
    const result = await listTopCatalogSongs(genre.value || undefined)
    if (requestId === songsRequestId) songs.value = result
  } catch (e: unknown) {
    if (requestId === songsRequestId) {
      // The old list belongs to another genre, so it must not stay on screen.
      songs.value = []
      error.value = message(e, 'Could not load the catalog songs')
    }
  } finally {
    if (requestId === songsRequestId) loading.value = false
  }
}

function selectGenre(event: Event) {
  const value = (event.target as HTMLSelectElement).value
  void router.replace({ query: value ? { genre: value } : {} })
}

async function add(song: DiscoverSong) {
  notice.value = ''
  error.value = ''
  adding.value = new Set(adding.value).add(song.wikidata_id)
  try {
    const created = await addCatalogSongToLibrary(song.wikidata_id)
    song.library_song_id = created.id
    notice.value = `Added "${song.title}" to your library, without chords.`
  } catch (e: unknown) {
    // Someone added it in the meantime: reload so the row shows the library
    // song. The reload clears errors, so the message is set after it.
    if (e instanceof ApiError && e.status === 409) await loadSongs()
    error.value = message(e, `Could not add "${song.title}"`)
  } finally {
    const next = new Set(adding.value)
    next.delete(song.wikidata_id)
    adding.value = next
  }
}

watch(genre, () => void loadSongs())

onMounted(async () => {
  try {
    genres.value = await listCatalogGenres()
  } catch (e: unknown) {
    error.value = message(e, 'Could not load the catalog genres')
    loading.value = false
    return
  }
  await loadSongs()
})
</script>

<template>
  <div class="discover-page">
    <div class="header">
      <h1>Discover</h1>
      <label v-if="genres.length" class="genre-picker">
        Genre
        <select :value="genre" aria-label="Genre" @change="selectGenre">
          <option value="">All genres</option>
          <option v-for="g in genres" :key="g.name" :value="g.name">
            {{ g.name }} ({{ g.song_count }})
          </option>
        </select>
      </label>
    </div>

    <AppNotice v-if="error" type="error" :message="error" />
    <AppNotice v-if="notice" type="success" :message="notice" />

    <div v-if="catalogEmpty" class="empty-catalog">
      <h2>The song catalog is not imported yet</h2>
      <p>
        Discover lists the best known songs from a local song catalog. Import it once on the server:
      </p>
      <pre><code>{{ IMPORT_COMMAND }}</code></pre>
      <p>Then reload this page. The deployment guide has the details.</p>
    </div>

    <div v-else-if="loading" class="loading">Loading...</div>

    <p v-else-if="!error && songs.length === 0" class="empty">No catalog songs in this genre.</p>

    <div v-else-if="songs.length" class="table-wrap">
      <table class="discover-table">
        <thead>
          <tr>
            <th scope="col">#</th>
            <th scope="col">Title</th>
            <th scope="col">Artist</th>
            <th scope="col">Year</th>
            <th scope="col">Listen</th>
            <th scope="col">Library</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(song, index) in songs" :key="song.wikidata_id">
            <td class="rank">{{ index + 1 }}</td>
            <td>{{ song.title }}</td>
            <td>{{ song.artist || 'Unknown' }}</td>
            <td>{{ song.release_year ?? '' }}</td>
            <td>
              <span class="links">
                <a
                  v-for="link in catalogLinks(song)"
                  :key="link.url"
                  :href="link.url"
                  target="_blank"
                  rel="noopener noreferrer"
                  >{{ link.label }}</a
                >
              </span>
            </td>
            <td>
              <router-link
                v-if="song.library_song_id"
                :to="`/songs/${song.library_song_id}`"
                class="in-library"
                >In library</router-link
              >
              <button
                v-else
                class="btn-secondary"
                :disabled="adding.has(song.wikidata_id)"
                :aria-label="`Add ${song.title} to my list`"
                @click="add(song)"
              >
                Add to my list
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<style scoped>
.header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 0.5rem;
  margin-bottom: 1rem;
}
.header h1 {
  margin: 0;
  font-size: 1.4rem;
}
.genre-picker {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  font-size: 0.9rem;
}
.btn-secondary {
  padding: 0.3rem 0.7rem;
  background: var(--surface);
  border: 1px solid var(--border);
  color: var(--text);
  border-radius: 4px;
  cursor: pointer;
  white-space: nowrap;
}
.btn-secondary:disabled {
  opacity: 0.6;
  cursor: default;
}
.table-wrap {
  overflow-x: auto;
}
.discover-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.9rem;
}
.discover-table th,
.discover-table td {
  padding: 0.4rem 0.5rem;
  border-bottom: 1px solid var(--border);
  text-align: left;
  vertical-align: middle;
}
.discover-table th {
  color: var(--text-muted);
  font-weight: 600;
}
.rank {
  color: var(--text-muted);
}
.links {
  display: flex;
  gap: 0.5rem;
}
.in-library {
  color: var(--accent);
  white-space: nowrap;
}
.empty-catalog {
  padding: 1rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 6px;
}
.empty-catalog h2 {
  margin-top: 0;
  font-size: 1.1rem;
}
.empty-catalog pre {
  overflow-x: auto;
  padding: 0.5rem;
  background: var(--bg);
  border-radius: 4px;
}
.loading,
.empty {
  color: var(--text-muted);
}
</style>
