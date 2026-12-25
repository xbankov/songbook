<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'

import { getCoverImage } from '../api/songbooks'
import { useSongbookStore } from '../stores/songbooks'
import { confirmAction } from '../composables/useConfirmDialog'
import AppNotice from './AppNotice.vue'

const props = defineProps<{
  songbookId: string
  hasImage: boolean
}>()

// The server checks these limits too; checking here saves a slow upload.
const MAX_IMAGE_BYTES = 10 * 1024 * 1024
const IMAGE_TYPES = ['image/jpeg', 'image/png', 'image/webp']

const store = useSongbookStore()
const imageUrl = ref('')
const error = ref('')
// True while a change is being saved. This component shows the error of a
// failed change, so the parent must keep it mounted until then.
const busy = defineModel<boolean>('busy', { required: true })

// Set once the stored image is replaced, removed or no longer needed, so a
// slow first download does not bring it back.
let storedImageOutdated = false

function message(e: unknown, fallback: string): string {
  return e instanceof Error ? e.message : fallback
}

function showImage(image: Blob | null) {
  if (imageUrl.value) URL.revokeObjectURL(imageUrl.value)
  imageUrl.value = image ? URL.createObjectURL(image) : ''
}

async function loadStoredImage() {
  try {
    const image = await getCoverImage(props.songbookId)
    if (!storedImageOutdated) showImage(image)
  } catch (e: unknown) {
    if (!storedImageOutdated) error.value = message(e, 'Could not load the cover image')
  }
}

async function upload(file: File) {
  error.value = ''
  if (!IMAGE_TYPES.includes(file.type)) {
    error.value = 'Choose a JPEG, PNG or WebP image.'
    return
  }
  if (file.size > MAX_IMAGE_BYTES) {
    error.value = 'That file is too large. The limit is 10 MB.'
    return
  }
  busy.value = true
  try {
    await store.uploadCoverImage(props.songbookId, file)
    storedImageOutdated = true
    showImage(file)
  } catch (e: unknown) {
    error.value = message(e, 'Could not upload the cover image')
  } finally {
    busy.value = false
  }
}

async function onFileChange(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  // Choosing the same file again must fire another change event.
  input.value = ''
  if (file) await upload(file)
}

async function remove() {
  error.value = ''
  await confirmAction({
    title: 'Remove the cover image?',
    message: 'The songbook will be printed without it. The image is deleted.',
    confirmLabel: 'Remove',
    danger: true,
    action: async () => {
      busy.value = true
      try {
        await store.deleteCoverImage(props.songbookId)
        storedImageOutdated = true
        showImage(null)
      } finally {
        busy.value = false
      }
    },
  })
}

onMounted(() => {
  if (props.hasImage) loadStoredImage()
})

onBeforeUnmount(() => {
  storedImageOutdated = true
  showImage(null)
})
</script>

<template>
  <section class="cover-image" aria-labelledby="cover-image-title">
    <h2 id="cover-image-title">Cover image</h2>
    <p class="hint">
      Printed on the cover page of the PDF. JPEG, PNG or WebP, up to 10 MB. Changes are saved right
      away.
    </p>
    <AppNotice v-if="error" type="error" :message="error" />
    <img v-if="imageUrl" :src="imageUrl" alt="Cover image" />
    <div class="cover-actions">
      <label class="btn-secondary" :class="{ disabled: busy }">
        {{ busy ? 'Saving…' : hasImage ? 'Replace image' : 'Add image' }}
        <input
          class="file-input"
          type="file"
          :accept="IMAGE_TYPES.join(',')"
          aria-label="Choose cover image"
          :disabled="busy"
          @change="onFileChange"
        />
      </label>
      <button v-if="hasImage" class="btn-secondary" :disabled="busy" @click="remove">
        Remove image
      </button>
    </div>
  </section>
</template>

<style scoped>
.cover-image {
  margin-bottom: 1rem;
  padding: 0.75rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 4px;
}
.cover-image h2 {
  margin: 0;
  font-size: 1rem;
}
.hint {
  margin: 0.25rem 0 0.5rem;
  color: var(--text-muted);
  font-size: 0.85rem;
}
.cover-image img {
  display: block;
  max-width: 100%;
  max-height: 240px;
  margin-bottom: 0.5rem;
}
.cover-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
}
.btn-secondary {
  position: relative;
  padding: 0.4rem 0.8rem;
  background: var(--surface);
  border: 1px solid var(--border);
  color: var(--text);
  border-radius: 4px;
  cursor: pointer;
  font-size: 0.85rem;
}
.btn-secondary:hover,
.btn-secondary:focus-within {
  border-color: var(--accent);
}
/* A label cannot be disabled, so it gets a class. The border overrides the hover colour. */
.btn-secondary:disabled,
.btn-secondary.disabled {
  border-color: var(--border);
  opacity: 0.5;
  cursor: not-allowed;
}
.file-input {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0 0 0 0);
  white-space: nowrap;
  border: 0;
}
</style>
