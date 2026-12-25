<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { downloadFile, openFile } from '../api/client'
import type { SongResponse } from '../api/songs'
import { useSongStore } from '../stores/songs'
import { confirmDeleteSong } from '../utils/confirmDeleteSong'
import AppNotice from './AppNotice.vue'
import DeleteButton from './DeleteButton.vue'

const props = defineProps<{
  song: SongResponse
  performance: boolean
  historyOpen: boolean
}>()

defineEmits<{
  'toggle-performance': []
  'toggle-history': []
}>()

const route = useRoute()
const router = useRouter()
const store = useSongStore()
const pdfError = ref('')
const exportError = ref('')

async function removeSong() {
  const { id } = props.song
  if (!(await confirmDeleteSong(props.song, store.deleteSong))) return
  // The user may have left the page while the song was being deleted.
  if (route.params.id === id) await router.push('/songs')
}

async function printSong() {
  pdfError.value = ''
  try {
    await openFile(`/api/export/song/${props.song.id}/pdf`)
  } catch (e: unknown) {
    pdfError.value = e instanceof Error ? e.message : 'Could not open PDF'
  }
}

function printBrowser() {
  router.push({ name: 'SongPrint', params: { id: props.song.id } })
}

async function downloadChordPro() {
  // The song prop can still be the previous song while the next one loads.
  if (props.song.id !== route.params.id) return
  exportError.value = ''
  try {
    await downloadFile(
      `/api/songs/${props.song.id}/export?format=chordpro`,
      `${props.song.title}.cho`,
    )
  } catch (e: unknown) {
    exportError.value = e instanceof Error ? e.message : 'Could not download ChordPro'
  }
}
</script>

<template>
  <AppNotice v-if="pdfError" type="error" :message="pdfError" />
  <AppNotice v-if="exportError" type="error" :message="exportError" />

  <div class="detail-actions">
    <button @click="$emit('toggle-performance')" class="btn-secondary" :aria-pressed="performance">
      Performance
    </button>
    <router-link :to="`/songs/${song.id}/edit`" class="btn-secondary">Edit</router-link>
    <button @click="printSong" class="btn-secondary">PDF</button>
    <button @click="downloadChordPro" class="btn-secondary">ChordPro</button>
    <button @click="printBrowser" class="btn-secondary">Print</button>
    <button @click="$emit('toggle-history')" class="btn-secondary">
      {{ historyOpen ? 'Hide History' : 'History' }}
    </button>
    <router-link to="/songs" class="btn-secondary">Back</router-link>
    <DeleteButton class="delete-song" :label="`Delete ${song.title}`" @click="removeSong" />
  </div>
</template>

<style scoped>
.detail-actions {
  display: flex;
  align-items: center;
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
.btn-secondary:hover {
  border-color: var(--accent);
}
/* Away from the everyday actions, so it is not hit by accident. */
.delete-song {
  margin-left: auto;
}
</style>
