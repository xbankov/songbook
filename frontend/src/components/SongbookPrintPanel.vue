<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'

import { apiDownload, downloadFile } from '../api/client'
import {
  listPrintPresets,
  type SongbookPrintPreset,
  type SongbookPrintSettings,
} from '../api/songbooks'
import { useSongbookStore } from '../stores/songbooks'
import {
  fromPrintSettingsForm,
  samePrintSettingsForm,
  toPrintSettingsForm,
} from '../utils/printSettings'

const props = defineProps<{
  songbookId: string
  songbookName: string
  settings: SongbookPrintSettings
}>()

// The colour the PDF uses for chords when the songbook sets none.
const DEFAULT_CHORD_COLOR = '#2c5282'

const store = useSongbookStore()
const form = ref(toPrintSettingsForm(props.settings))
// The stored settings. Download and the preview render these, so edits must
// be saved before they show up in the PDF.
const savedForm = ref(toPrintSettingsForm(props.settings))
const unsaved = computed(() => !samePrintSettingsForm(form.value, savedForm.value))
const presets = ref<SongbookPrintPreset[]>([])
const presetId = ref('')
const error = ref('')
const saving = ref(false)
const saved = ref(false)
const previewUrl = ref('')
const previewLoading = ref(false)
const previewError = ref('')

// Counts preview renders, so a slow render that finishes after a newer one,
// or after the panel closes, is dropped instead of shown or leaked.
let previewRequest = 0

const pdfPath = () => `/api/export/songbook/${props.songbookId}/pdf`

function message(e: unknown, fallback: string): string {
  return e instanceof Error ? e.message : fallback
}

async function loadPresets() {
  try {
    presets.value = await listPrintPresets()
  } catch (e: unknown) {
    error.value = message(e, 'Could not load print presets')
  }
}

function setPreview(url: string) {
  if (previewUrl.value) URL.revokeObjectURL(previewUrl.value)
  previewUrl.value = url
}

/** Render the stored settings, so the preview matches what Download gives. */
async function refreshPreview() {
  const request = ++previewRequest
  const isLatest = () => request === previewRequest
  previewLoading.value = true
  previewError.value = ''
  try {
    const blob = await apiDownload(pdfPath())
    if (isLatest()) setPreview(URL.createObjectURL(blob))
  } catch (e: unknown) {
    if (!isLatest()) return
    setPreview('')
    previewError.value = message(e, 'Could not render the preview')
  } finally {
    if (isLatest()) previewLoading.value = false
  }
}

function applyPreset() {
  const preset = presets.value.find((item) => item.id === presetId.value)
  if (!preset) return
  form.value = toPrintSettingsForm(preset.settings)
  saved.value = false
}

function resetToDefaults() {
  form.value = toPrintSettingsForm({})
  presetId.value = ''
  saved.value = false
}

async function save() {
  error.value = ''
  saved.value = false
  let settings: SongbookPrintSettings
  try {
    settings = fromPrintSettingsForm(form.value)
  } catch (e: unknown) {
    error.value = message(e, 'Invalid print settings')
    return
  }
  saving.value = true
  try {
    const book = await store.updateSongbook(props.songbookId, { print_settings: settings })
    form.value = toPrintSettingsForm(book.print_settings)
    savedForm.value = toPrintSettingsForm(book.print_settings)
    saved.value = true
  } catch (e: unknown) {
    error.value = message(e, 'Could not save print settings')
    return
  } finally {
    saving.value = false
  }
  await refreshPreview()
}

async function downloadPdf() {
  error.value = ''
  try {
    await downloadFile(pdfPath(), `${props.songbookName}.pdf`)
  } catch (e: unknown) {
    error.value = message(e, 'Could not download the PDF')
  }
}

onMounted(() => {
  loadPresets()
  refreshPreview()
})

onBeforeUnmount(() => {
  previewRequest += 1
  setPreview('')
})
</script>

<template>
  <section class="print-panel" aria-label="Print settings">
    <div class="print-form">
      <div class="preset-row">
        <label>
          Preset
          <select v-model="presetId" class="field" @change="applyPreset">
            <option value="" disabled>Choose a preset...</option>
            <option v-for="preset in presets" :key="preset.id" :value="preset.id">
              {{ preset.name }}
            </option>
          </select>
        </label>
        <button type="button" class="btn-secondary" @click="resetToDefaults">Use defaults</button>
      </div>

      <p class="hint">
        Settings left on "Default" follow the global settings or the built-in layout.
      </p>

      <div class="grid">
        <label>
          Paper size
          <select v-model="form.paper_size" class="field">
            <option value="">Default (A4)</option>
            <option value="A4">A4</option>
            <option value="A5">A5</option>
            <option value="Letter">Letter</option>
          </select>
        </label>
        <label>
          Orientation
          <select v-model="form.orientation" class="field">
            <option value="">Default (portrait)</option>
            <option value="portrait">Portrait</option>
            <option value="landscape">Landscape</option>
          </select>
        </label>
        <label>
          Margin (mm)
          <input
            v-model="form.margin_mm"
            class="field"
            type="number"
            min="5"
            max="40"
            step="1"
            placeholder="Default (15)"
          />
        </label>
        <label>
          Font size (pt)
          <input
            v-model="form.font_size"
            class="field"
            type="number"
            min="6"
            max="24"
            step="1"
            placeholder="Default"
          />
        </label>
        <label>
          Chord weight
          <select v-model="form.chord_weight" class="field">
            <option value="">Default (bold)</option>
            <option value="bold">Bold</option>
            <option value="normal">Normal</option>
          </select>
        </label>
        <div class="color-field">
          <label>
            Chord colour
            <input
              class="field"
              type="color"
              :value="form.chord_color || DEFAULT_CHORD_COLOR"
              @input="form.chord_color = ($event.target as HTMLInputElement).value"
            />
          </label>
          <button
            v-if="form.chord_color"
            type="button"
            class="btn-link"
            @click="form.chord_color = ''"
          >
            Default
          </button>
          <span v-else class="hint">Default</span>
        </div>
        <label>
          Section labels
          <select v-model="form.section_labels" class="field">
            <option value="">Default (underlined)</option>
            <option value="underlined">Underlined</option>
            <option value="plain">Plain</option>
            <option value="hidden">Hidden</option>
          </select>
        </label>
        <label>
          Page breaks
          <select v-model="form.page_breaks" class="field">
            <option value="">Default (new page per song)</option>
            <option value="new_page">New page per song</option>
            <option value="keep_together">Keep each song together</option>
          </select>
        </label>
        <label>
          Page numbers
          <select v-model="form.page_numbers" class="field">
            <option value="">Default (on)</option>
            <option value="true">On</option>
            <option value="false">Off</option>
          </select>
        </label>
        <label>
          Cover page
          <select v-model="form.cover_page" class="field">
            <option value="">Default (on)</option>
            <option value="true">On</option>
            <option value="false">Off</option>
          </select>
        </label>
        <label>
          Table of contents
          <select v-model="form.table_of_contents" class="field">
            <option value="">Default (on)</option>
            <option value="true">On</option>
            <option value="false">Off</option>
          </select>
        </label>
        <label>
          Booklet (A5 on A4)
          <select v-model="form.booklet" class="field" aria-describedby="booklet-hint">
            <option value="">Default (off)</option>
            <option value="true">On</option>
            <option value="false">Off</option>
          </select>
        </label>
        <label>
          Long songs on a left page
          <select
            v-model="form.long_songs_start_left"
            class="field"
            aria-describedby="long-songs-hint"
          >
            <option value="">Default (off)</option>
            <option value="true">On</option>
            <option value="false">Off</option>
          </select>
        </label>
        <label>
          Columns for new songs
          <select v-model="form.default_columns" class="field">
            <option value="">Default (1)</option>
            <option value="1">1 column</option>
            <option value="2">2 columns</option>
          </select>
        </label>
      </div>
      <p id="booklet-hint" class="hint">
        Booklet needs A5 portrait. Print the PDF on both sides of A4, flipping on the short edge,
        then fold the stack in the middle.
      </p>
      <p id="long-songs-hint" class="hint">
        Long songs on a left page: a song longer than one page starts on a left page, so a two-page
        song needs no page turn. A blank page is added before it when needed.
      </p>

      <p v-if="error" class="print-error" role="alert">{{ error }}</p>
      <div class="print-actions">
        <button type="button" class="btn-primary" :disabled="saving" @click="save">
          {{ saving ? 'Saving...' : 'Save print settings' }}
        </button>
        <button type="button" class="btn-secondary" :disabled="unsaved" @click="downloadPdf">
          Download PDF
        </button>
        <span v-if="unsaved" class="hint">Unsaved changes: save them to download the PDF.</span>
        <span v-else-if="saved" class="hint" role="status">Saved</span>
      </div>
    </div>

    <div class="preview">
      <div class="preview-head">
        <span>Preview (saved settings)</span>
        <button type="button" class="btn-link" :disabled="previewLoading" @click="refreshPreview">
          Refresh
        </button>
      </div>
      <p v-if="previewLoading" class="hint">Rendering...</p>
      <p v-else-if="previewError" class="print-error" role="alert">{{ previewError }}</p>
      <iframe
        v-if="previewUrl"
        :src="previewUrl"
        class="preview-frame"
        title="Songbook PDF preview"
      ></iframe>
    </div>
  </section>
</template>

<style scoped>
.print-panel {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 1rem;
  margin-bottom: 1rem;
  padding: 0.75rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 4px;
}
@media (max-width: 800px) {
  .print-panel {
    grid-template-columns: minmax(0, 1fr);
  }
}
.preset-row {
  display: flex;
  gap: 0.5rem;
  align-items: flex-end;
  flex-wrap: wrap;
}
.grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(11rem, 1fr));
  gap: 0.5rem;
}
label {
  display: flex;
  flex-direction: column;
  gap: 0.2rem;
  font-size: 0.8rem;
  color: var(--text-muted);
}
.field {
  padding: 0.35rem;
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: 4px;
  color: var(--text);
}
input[type='color'].field {
  height: 2rem;
  padding: 0.1rem;
}
.color-field {
  display: flex;
  align-items: flex-end;
  gap: 0.4rem;
}
.color-field label {
  flex: 1;
}
.hint {
  margin: 0.4rem 0;
  font-size: 0.8rem;
  color: var(--text-muted);
}
.print-error {
  margin: 0.5rem 0;
  color: #e74c3c;
  font-size: 0.85rem;
}
.print-actions {
  display: flex;
  gap: 0.5rem;
  align-items: center;
  margin-top: 0.75rem;
  flex-wrap: wrap;
}
.preview-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 0.85rem;
  color: var(--text-muted);
}
.preview-frame {
  width: 100%;
  height: 28rem;
  margin-top: 0.4rem;
  border: 1px solid var(--border);
  border-radius: 4px;
  background: #fff;
}
.btn-primary {
  padding: 0.4rem 1rem;
  background: var(--accent);
  color: #fff;
  border: none;
  border-radius: 4px;
  cursor: pointer;
}
.btn-primary:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}
.btn-secondary:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}
.btn-secondary {
  padding: 0.4rem 0.8rem;
  background: var(--bg);
  border: 1px solid var(--border);
  color: var(--text);
  border-radius: 4px;
  cursor: pointer;
  font-size: 0.85rem;
}
.btn-link {
  background: none;
  border: none;
  color: var(--accent);
  cursor: pointer;
  font-size: 0.8rem;
  padding: 0.2rem;
}
</style>
