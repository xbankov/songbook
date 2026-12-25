<script setup lang="ts">
import { ref, onMounted, onBeforeUnmount } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useSongStore } from '../stores/songs'
import ChordProEditor from '../components/ChordProEditor.vue'
import SongDisplay from '../components/SongDisplay.vue'
import AppNotice from '../components/AppNotice.vue'
import { confirmAction } from '../composables/useConfirmDialog'

const route = useRoute()
const router = useRouter()
const store = useSongStore()

const isEdit = !!route.params.id
const title = ref('')
const artist = ref('')
const capo = ref(0)
const key = ref('')
const body = ref('')
const difficulty = ref('')
const genre = ref('')
const saving = ref(false)
const error = ref('')
const saved = ref(false)
// Set when the form was filled from a Guitar Pro file; stored with the new
// song so it is clear where the text came from.
const derivedFromTab = ref<string | null>(null)
const draftNotice = ref('')
const readingTab = ref(false)
let savedTimer: ReturnType<typeof setTimeout> | null = null

// The form as last loaded or saved, to detect unsaved edits.
let savedSnapshot = ''
function formSnapshot(): string {
  return JSON.stringify([
    title.value,
    artist.value,
    capo.value,
    key.value,
    body.value,
    difficulty.value,
    genre.value,
  ])
}

function tagValue(tags: string[], prefix: string): string {
  return tags.find((tag) => tag.startsWith(prefix))?.slice(prefix.length) || ''
}

function buildTags(): string[] {
  // A new song must not inherit tags from a previously viewed song.
  const current = isEdit ? store.current?.tags || [] : []
  const otherTags = current.filter(
    (tag) => !tag.startsWith('difficulty:') && !tag.startsWith('genre:'),
  )
  const extraDifficulties = current.filter((tag) => tag.startsWith('difficulty:')).slice(1)
  const extraGenres = current.filter((tag) => tag.startsWith('genre:')).slice(1)
  const tags = [...otherTags, ...extraDifficulties, ...extraGenres]
  if (difficulty.value) tags.push(`difficulty:${difficulty.value}`)
  if (genre.value.trim()) tags.push(`genre:${genre.value.trim().toLowerCase()}`)
  return tags
}

onBeforeUnmount(() => {
  if (savedTimer) clearTimeout(savedTimer)
})

onMounted(async () => {
  if (isEdit) {
    await store.fetchSong(route.params.id as string)
    if (store.current) {
      title.value = store.current.title
      artist.value = store.current.artist
      capo.value = store.current.capo
      key.value = store.current.key || ''
      body.value = store.current.body
      const tags = store.current.tags || []
      difficulty.value = tagValue(tags, 'difficulty:')
      genre.value = tagValue(tags, 'genre:')
      savedSnapshot = formSnapshot()
    }
  }
})

async function save(): Promise<boolean> {
  saving.value = true
  error.value = ''
  saved.value = false
  try {
    if (isEdit) {
      // Snapshot what is sent, before the request: anything typed while the
      // save is in flight must stay "unsaved".
      const sent = formSnapshot()
      const song = await store.updateSong(route.params.id as string, {
        title: title.value,
        artist: artist.value,
        capo: capo.value,
        key: key.value || undefined,
        body: body.value,
        tags: buildTags(),
      })
      if (formSnapshot() === sent) {
        // Show what the server stored: it strips header tags from the body
        // and may fill empty fields from them (#37).
        title.value = song.title
        artist.value = song.artist
        capo.value = song.capo
        key.value = song.key || ''
        body.value = song.body
        savedSnapshot = formSnapshot()
      } else {
        savedSnapshot = sent
      }
      saved.value = true
      if (savedTimer) clearTimeout(savedTimer)
      savedTimer = setTimeout(() => {
        saved.value = false
        savedTimer = null
      }, 2000)
    } else {
      const song = await store.createSong({
        title: title.value,
        artist: artist.value,
        capo: capo.value,
        key: key.value || undefined,
        body: body.value,
        tags: buildTags(),
        ...(derivedFromTab.value ? { metadata_: { derived_from_tab: derivedFromTab.value } } : {}),
      })
      router.replace(`/songs/${song.id}?created=1`)
    }
    return true
  } catch (e: unknown) {
    error.value = e instanceof Error ? e.message : 'Save failed'
    return false
  } finally {
    saving.value = false
  }
}

const TAB_EXTENSIONS = ['.gp3', '.gp4', '.gp5', '.gpx', '.gp']
const MAX_TAB_BYTES = 10 * 1024 * 1024

async function loadTabDraft(file: File) {
  const extension = `.${file.name.split('.').pop()?.toLowerCase() ?? ''}`
  if (!TAB_EXTENSIONS.includes(extension)) {
    error.value = 'Choose a Guitar Pro file (.gp3, .gp4, .gp5, .gpx or .gp).'
    return
  }
  if (file.size > MAX_TAB_BYTES) {
    error.value = 'That file is too large. The limit is 10 MB.'
    return
  }
  if (title.value || artist.value || key.value || body.value) {
    const confirmed = await confirmAction({
      title: 'Replace the song with this draft?',
      message: `The title, artist, key and song text will come from ${file.name}.`,
      confirmLabel: 'Replace',
    })
    if (!confirmed) return
  }

  error.value = ''
  draftNotice.value = ''
  readingTab.value = true
  let reader: typeof import('../utils/guitarProDraft') | null = null
  try {
    // Loaded on demand: the tab reader is large and most new songs do not need it.
    reader = await import('../utils/guitarProDraft')
    const data = new Uint8Array(await file.arrayBuffer())
    const draft = reader.readGuitarProDraft(data)
    title.value = draft.title
    artist.value = draft.artist
    key.value = draft.key || ''
    body.value = draft.body
    derivedFromTab.value = file.name
    draftNotice.value =
      reader.draftNotice(draft) || `Draft from ${file.name}. Review it, then save.`
  } catch (e: unknown) {
    if (
      reader &&
      (e instanceof reader.EmptyGuitarProDraftError || e instanceof reader.UnreadableGuitarProError)
    ) {
      error.value = e.message
    } else {
      console.error('Could not build a draft from a Guitar Pro file', e)
      error.value = 'This file could not be turned into a draft. Try again, or reload the page.'
    }
  } finally {
    readingTab.value = false
  }
}

async function onTabFileChange(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (file) await loadTabDraft(file)
}

async function transpose(interval: number) {
  if (!isEdit) return
  error.value = ''
  // The server transposes the stored song, so save unsaved edits first;
  // otherwise the result would replace them.
  if (formSnapshot() !== savedSnapshot && !(await save())) return
  try {
    const song = await store.transposeSong(route.params.id as string, interval)
    body.value = song.body
    key.value = song.key || ''
    savedSnapshot = formSnapshot()
  } catch (e: unknown) {
    error.value = e instanceof Error ? e.message : 'Transpose failed'
  }
}
</script>

<template>
  <div class="edit-page">
    <h1>{{ isEdit ? 'Edit Song' : 'New Song' }}</h1>

    <AppNotice v-if="error" type="error" :message="error" />
    <AppNotice v-if="saved" type="success" message="Saved" />
    <AppNotice v-if="draftNotice" type="info" :message="draftNotice" />

    <div v-if="!isEdit" class="tab-draft">
      <label for="tab-draft-file">Start from a Guitar Pro file</label>
      <input
        id="tab-draft-file"
        type="file"
        accept=".gp3,.gp4,.gp5,.gpx,.gp"
        :disabled="readingTab"
        @change="onTabFileChange"
      />
      <p class="hint">
        Uses the lyrics and chord names stored in the file. Nothing is saved until you press Save.
      </p>
    </div>

    <form @submit.prevent="save" class="edit-form">
      <div class="form-row">
        <div class="field">
          <label>Title</label>
          <input v-model="title" type="text" required />
        </div>
        <div class="field">
          <label>Artist</label>
          <input v-model="artist" type="text" required />
        </div>
      </div>
      <div class="form-row">
        <div class="field">
          <label>Capo (fret)</label>
          <input v-model.number="capo" type="number" min="0" max="11" />
        </div>
        <div class="field">
          <label>Key</label>
          <input v-model="key" placeholder="e.g. G, Am" />
        </div>
        <div v-if="isEdit" class="field">
          <label>Transpose</label>
          <div class="transpose-actions">
            <button type="button" @click="transpose(-1)" class="btn-sm">-1</button>
            <button type="button" @click="transpose(1)" class="btn-sm">+1</button>
          </div>
        </div>
      </div>

      <div class="form-row">
        <div class="field">
          <label>Difficulty</label>
          <select v-model="difficulty">
            <option value="">Not set</option>
            <option value="easy">Easy</option>
            <option value="medium">Medium</option>
            <option value="hard">Hard</option>
          </select>
        </div>
        <div class="field">
          <label>Genre</label>
          <input v-model="genre" type="text" placeholder="e.g. bluegrass" maxlength="128" />
        </div>
      </div>

      <div class="field">
        <label>ChordPro Body</label>
        <ChordProEditor v-model="body" />
      </div>

      <div class="form-actions">
        <button type="submit" class="btn-primary" :disabled="saving">
          {{ saving ? 'Saving...' : 'Save' }}
        </button>
        <router-link v-if="isEdit" :to="`/songs/${route.params.id}`" class="btn-secondary">
          Cancel
        </router-link>
        <router-link v-else to="/songs" class="btn-secondary">Cancel</router-link>
      </div>
    </form>

    <div v-if="body" class="preview">
      <h2>Preview</h2>
      <SongDisplay
        :chordpro="body"
        :title="title || 'Preview'"
        :artist="artist || 'Artist'"
        :capo="capo || 0"
        :song-key="key || null"
      />
    </div>
  </div>
</template>

<style scoped>
.edit-form {
  max-width: 800px;
}
.tab-draft {
  max-width: 800px;
  margin-bottom: 1rem;
}
.tab-draft label {
  display: block;
  font-size: 0.85rem;
  margin-bottom: 0.25rem;
  color: var(--text-muted);
}
.tab-draft .hint {
  margin: 0.25rem 0 0;
  font-size: 0.8rem;
  color: var(--text-muted);
}
.form-row {
  display: flex;
  gap: 1rem;
  margin-bottom: 1rem;
}
.form-row .field {
  flex: 1;
}
.field {
  margin-bottom: 1rem;
}
.field label {
  display: block;
  font-size: 0.85rem;
  margin-bottom: 0.25rem;
  color: var(--text-muted);
}
.field input,
.field select {
  width: 100%;
  padding: 0.5rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 4px;
  color: var(--text);
  font-size: 0.95rem;
}
.field input:focus,
.field select:focus {
  outline: none;
  border-color: var(--accent);
}
.field input[type='number'] {
  max-width: 80px;
}
.form-actions {
  display: flex;
  gap: 0.5rem;
  margin-top: 1rem;
}
.btn-primary {
  padding: 0.5rem 1.5rem;
  background: var(--accent);
  color: #fff;
  border: none;
  border-radius: 4px;
  cursor: pointer;
}
.btn-primary:disabled {
  opacity: 0.6;
}
.btn-secondary {
  padding: 0.5rem 1rem;
  background: var(--surface);
  border: 1px solid var(--border);
  color: var(--text);
  border-radius: 4px;
  cursor: pointer;
  text-decoration: none;
  font-size: 0.9rem;
}
.btn-sm {
  padding: 0.3rem 0.6rem;
  background: var(--surface);
  border: 1px solid var(--border);
  color: var(--text);
  border-radius: 3px;
  cursor: pointer;
}
.btn-sm:hover {
  border-color: var(--accent);
}
.transpose-actions {
  display: flex;
  gap: 0.25rem;
}
.preview {
  margin-top: 2rem;
  padding-top: 1rem;
  border-top: 1px solid var(--border);
}
.preview h2 {
  font-size: 1.1rem;
  margin-bottom: 1rem;
}
</style>
