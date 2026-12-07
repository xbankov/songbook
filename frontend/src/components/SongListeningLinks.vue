<script setup lang="ts">
import { computed, ref } from 'vue'

import AppNotice from './AppNotice.vue'
import { setListeningLinks, type SongResponse } from '../api/songs'
import { readListeningLinks } from '../utils/listeningLinks'

const props = defineProps<{ song: SongResponse }>()
const emit = defineEmits<{ updated: [song: SongResponse] }>()

const links = computed(() => readListeningLinks(props.song.metadata))
// Index of the link being changed, links.length while adding, or null.
const editingIndex = ref<number | null>(null)
const input = ref('')
const error = ref('')
const saving = ref(false)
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

async function save(urls: string[]) {
  error.value = ''
  saving.value = true
  try {
    const updated = await setListeningLinks(props.song.id, urls)
    editingIndex.value = null
    openPlayers.value = new Set()
    emit('updated', updated)
  } catch (e: unknown) {
    error.value = e instanceof Error ? e.message : 'Could not save the listening links'
  } finally {
    saving.value = false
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

function remove(index: number) {
  void save(links.value.filter((_, i) => i !== index).map((link) => link.url))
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
      <button
        class="btn-secondary"
        :aria-label="`Change link: ${link.label}`"
        :disabled="saving"
        @click="startEdit(index)"
      >
        Change
      </button>
      <button
        class="btn-danger-sm"
        :title="`Remove link: ${link.label}`"
        :aria-label="`Remove link: ${link.label}`"
        :disabled="saving"
        @click="remove(index)"
      >
        ×
      </button>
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
    <button v-else class="btn-secondary" :disabled="saving" @click="startEdit(links.length)">
      Add listening link
    </button>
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
.listening-form {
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
