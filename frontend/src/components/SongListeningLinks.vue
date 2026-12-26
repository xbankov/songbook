<script setup lang="ts">
import { computed, ref } from 'vue'

import AppNotice from './AppNotice.vue'
import DeleteButton from './DeleteButton.vue'
import {
  chooseSpotifyLink,
  findSpotifyLink,
  setListeningLinks,
  type SongResponse,
  type SpotifyTrack,
} from '../api/songs'
import { confirmAction } from '../composables/useConfirmDialog'
import { readListeningLinks } from '../utils/listeningLinks'

const props = defineProps<{ song: SongResponse }>()
const emit = defineEmits<{ updated: [song: SongResponse] }>()

const links = computed(() => readListeningLinks(props.song.metadata))
// Index of the link being changed, links.length while adding, or null.
const editingIndex = ref<number | null>(null)
const input = ref('')
const error = ref('')
const saving = ref(false)
// Tracks a lookup offered because it was not sure; nothing is saved until
// the user picks one.
const candidates = ref<SpotifyTrack[]>([])
const lookupFailed = ref(false)
const lookupNote = ref('')
const hasSpotifyLink = computed(() => links.value.some((link) => link.service === 'spotify'))
// Spotify players the user asked for, by link URL. Nothing loads before that.
const openPlayers = ref(new Set<string>())

function startEdit(index: number) {
  editingIndex.value = index
  input.value = links.value[index]?.url ?? ''
  error.value = ''
}

function togglePlayer(url: string) {
  const next = new Set(openPlayers.value)
  if (next.has(url)) next.delete(url)
  else next.add(url)
  openPlayers.value = next
}

async function storeLinks(urls: string[]) {
  error.value = ''
  saving.value = true
  try {
    const updated = await setListeningLinks(props.song.id, urls)
    editingIndex.value = null
    openPlayers.value = new Set()
    // A lookup result no longer applies once the links were edited by hand.
    lookupNote.value = ''
    candidates.value = []
    emit('updated', updated)
  } finally {
    saving.value = false
  }
}

async function save(urls: string[]) {
  try {
    await storeLinks(urls)
  } catch (e: unknown) {
    error.value = e instanceof Error ? e.message : 'Could not save the listening links'
  }
}

function submitEdit() {
  const index = editingIndex.value
  if (index === null) return
  const urls = links.value.map((link) => link.url)
  const value = input.value.trim()
  if (value) urls.splice(index, 1, value)
  else urls.splice(index, 1)
  void save(urls)
}

function trackLabel(track: { title: string; artist: string | null }): string {
  return track.artist ? `${track.title} · ${track.artist}` : track.title
}

async function runLookup(action: () => Promise<SongResponse | null>) {
  error.value = ''
  lookupNote.value = ''
  saving.value = true
  try {
    const updated = await action()
    lookupFailed.value = false
    if (updated) emit('updated', updated)
  } catch (e: unknown) {
    lookupFailed.value = true
    const reason = e instanceof Error ? e.message : 'Unknown error'
    error.value = `Could not look up a Spotify link: ${reason}`
  } finally {
    saving.value = false
  }
}

function findSpotify() {
  void runLookup(async () => {
    const result = await findSpotifyLink(props.song.id)
    candidates.value = result.candidates
    if (!result.found && !result.candidates.length) {
      lookupNote.value = 'No Spotify link found in the catalog. You can add one by hand.'
    }
    return result.found ? result.song : null
  })
}

function chooseSpotify(track: SpotifyTrack) {
  void runLookup(async () => {
    const updated = await chooseSpotifyLink(props.song.id, track.wikidata_id)
    candidates.value = []
    return updated
  })
}

async function remove(index: number) {
  const { label, url } = links.value[index]
  const rest = links.value.filter((_, i) => i !== index).map((link) => link.url)
  await confirmAction({
    title: `Remove the link “${label}”?`,
    message: `${url} is removed from this song.`,
    confirmLabel: 'Remove',
    danger: true,
    action: () => storeLinks(rest),
  })
}
</script>

<template>
  <div class="listening-links">
    <AppNotice v-if="error" type="error" :message="error" />
    <div v-for="(link, index) in links" :key="`${index}-${link.url}`" class="listening-link">
      <template v-if="link.spotifyTrackId">
        <!-- The player loads only on request: no third-party request per view. -->
        <button class="btn-secondary" @click="togglePlayer(link.url)">
          {{ openPlayers.has(link.url) ? 'Hide Spotify player' : 'Play on Spotify' }}
        </button>
      </template>
      <a :href="link.url" target="_blank" rel="noopener noreferrer" class="listening-open">{{
        link.label
      }}</a>
      <span v-if="link.found" class="listening-found">
        Spotify link found: {{ trackLabel(link.found) }} (from catalog)
      </span>
      <button
        class="btn-secondary"
        :aria-label="`Change link: ${link.label}`"
        :disabled="saving"
        @click="startEdit(index)"
      >
        Change
      </button>
      <DeleteButton
        :label="`Remove link: ${link.label}`"
        :disabled="saving"
        @click="remove(index)"
      />
      <div v-if="link.spotifyTrackId && openPlayers.has(link.url)" class="spotify-player">
        <iframe
          :src="`https://open.spotify.com/embed/track/${link.spotifyTrackId}`"
          title="Spotify player"
          allow="encrypted-media; clipboard-write; fullscreen; picture-in-picture"
          referrerpolicy="strict-origin-when-cross-origin"
          loading="lazy"
        ></iframe>
      </div>
    </div>
    <AppNotice v-if="lookupNote" :message="lookupNote" />
    <div
      v-if="candidates.length"
      class="spotify-candidates"
      role="group"
      aria-label="Spotify tracks to choose from"
    >
      <p>The catalog is not sure which Spotify track this is. Pick one:</p>
      <div v-for="track in candidates" :key="track.wikidata_id" class="spotify-candidate">
        <span>{{ trackLabel(track) }}</span>
        <button
          class="btn-secondary"
          :aria-label="`Use Spotify track: ${trackLabel(track)}`"
          :disabled="saving"
          @click="chooseSpotify(track)"
        >
          Use this
        </button>
      </div>
      <button class="btn-secondary" :disabled="saving" @click="candidates = []">
        None of these
      </button>
    </div>
    <form v-if="editingIndex !== null" class="listening-form" @submit.prevent="submitEdit">
      <input
        v-model="input"
        class="listening-input"
        type="text"
        inputmode="url"
        placeholder="https://open.spotify.com/track/…"
        aria-label="Listening link"
      />
      <button type="submit" class="btn-secondary" :disabled="saving">Save</button>
      <button type="button" class="btn-secondary" @click="editingIndex = null">Cancel</button>
    </form>
    <div v-else class="listening-actions">
      <button class="btn-secondary" :disabled="saving" @click="startEdit(links.length)">
        Add listening link
      </button>
      <!-- Reads only the local catalog, and only on request. -->
      <button
        v-if="!hasSpotifyLink && !candidates.length"
        class="btn-secondary"
        :disabled="saving"
        @click="findSpotify"
      >
        {{ lookupFailed ? 'Try finding the Spotify link again' : 'Find Spotify link' }}
      </button>
    </div>
  </div>
</template>

<style scoped>
.listening-links {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 0.5rem;
  margin-bottom: 1rem;
}
.listening-link,
.listening-form,
.listening-actions,
.spotify-candidate {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 0.5rem;
  width: 100%;
}
.listening-open {
  color: var(--accent);
  font-size: 0.85rem;
}
.listening-found {
  color: var(--text-muted);
  font-size: 0.8rem;
}
.spotify-candidates {
  display: flex;
  flex-direction: column;
  gap: 0.4rem;
  font-size: 0.85rem;
}
.spotify-candidates p {
  margin: 0;
}
.listening-input {
  flex: 1;
  min-width: 220px;
  padding: 0.4rem 0.5rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 4px;
  color: var(--text);
}
.spotify-player {
  flex-basis: 100%;
  max-width: 640px;
  height: 152px;
}
.spotify-player iframe {
  width: 100%;
  height: 100%;
  border: 0;
  border-radius: 12px;
}
@media print {
  .listening-links {
    display: none !important;
  }
}
</style>
