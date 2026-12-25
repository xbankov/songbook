<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import type { SongAnalysis } from '../api/songs'
import { useSongStore } from '../stores/songs'
import { confirmAction } from '../composables/useConfirmDialog'
import AppNotice from './AppNotice.vue'

const props = defineProps<{
  analysis: SongAnalysis
  songId: string
}>()

const emit = defineEmits<{
  // A success message once the suggested key became the song key.
  applied: [message: string]
}>()

const route = useRoute()
const store = useSongStore()
const keyPanelOpen = ref(false)
const keyPanel = ref<HTMLElement | null>(null)
const keyToggle = ref<HTMLButtonElement | null>(null)
const applyingKey = ref(false)
const keyError = ref('')

const suggestedKey = computed(() => props.analysis.suggested_key)
const keyConfidence = computed(() => props.analysis.confidence)
const keyMethod = computed(() => props.analysis.method)
const keyType = computed(() => props.analysis.key_type)
const keyChordCount = computed(() => props.analysis.chord_count)
const keyChords = computed(() => props.analysis.key_chords)
const keyEvidence = computed(() => props.analysis.chords)

const keyInKeyCount = computed(() =>
  keyEvidence.value
    .filter((chord) => chord.in_key)
    .reduce((total, chord) => total + chord.count, 0),
)

function closeKeyPanel() {
  if (!keyPanelOpen.value) return
  keyPanelOpen.value = false
  keyToggle.value?.focus()
}

function toggleKeyPanel() {
  if (keyPanelOpen.value) {
    closeKeyPanel()
    return
  }
  keyError.value = ''
  keyPanelOpen.value = true
  void nextTick(() => keyPanel.value?.focus())
}

function onKeyPanelPointerDown(event: PointerEvent) {
  const target = event.target as Node
  if (keyPanel.value?.contains(target) || keyToggle.value?.contains(target)) return
  closeKeyPanel()
}

function onKeyPanelKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') closeKeyPanel()
}

watch(keyPanelOpen, (open) => {
  if (open) {
    document.addEventListener('pointerdown', onKeyPanelPointerDown)
    document.addEventListener('keydown', onKeyPanelKeydown)
  } else {
    document.removeEventListener('pointerdown', onKeyPanelPointerDown)
    document.removeEventListener('keydown', onKeyPanelKeydown)
  }
})

async function applySuggestedKey() {
  const key = suggestedKey.value
  const songId = props.songId
  if (!key) return
  const confirmed = await confirmAction({
    title: `Use ${key} as the song key?`,
    message: 'This creates a new version of the song.',
    confirmLabel: `Use ${key}`,
  })
  if (!confirmed) return
  applyingKey.value = true
  keyError.value = ''
  try {
    const updated = await store.updateSong(songId, { key })
    // Ignore a late response after navigating to another song.
    if (route.params.id !== songId) return
    emit('applied', `Song key set to ${updated.key ?? key} (version ${updated.version})`)
    closeKeyPanel()
  } catch (e: unknown) {
    if (route.params.id !== songId) return
    keyError.value = e instanceof Error ? e.message : 'Could not set the song key'
  } finally {
    applyingKey.value = false
  }
}

onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', onKeyPanelPointerDown)
  document.removeEventListener('keydown', onKeyPanelKeydown)
})
</script>

<template>
  <div class="key-suggestion">
    <button
      ref="keyToggle"
      class="key-suggestion-toggle"
      :aria-expanded="keyPanelOpen"
      aria-controls="key-analysis"
      @click="toggleKeyPanel"
    >
      <span
        >Suggested key: <strong>{{ suggestedKey }}</strong></span
      >
      <span v-if="keyConfidence !== null" class="confidence">{{ keyConfidence }}% confidence</span>
      <span class="key-details">{{ keyPanelOpen ? 'Hide details' : 'Details' }}</span>
    </button>

    <div
      v-if="keyPanelOpen"
      id="key-analysis"
      ref="keyPanel"
      class="key-panel"
      role="dialog"
      aria-label="Suggested key details"
      tabindex="-1"
    >
      <h2>{{ suggestedKey }} · {{ keyType || 'key' }} · {{ keyConfidence }}% confidence</h2>
      <p class="key-method">
        Detected by {{ keyMethod || 'chord analysis' }}: {{ keyInKeyCount }} of
        {{ keyChordCount }} chord occurrences belong to this key.
      </p>
      <p v-if="keyChords.length" class="key-scale">Key chords: {{ keyChords.join(' · ') }}</p>
      <h3>Strongest chords</h3>
      <ul class="key-evidence">
        <li v-for="chord in keyEvidence.slice(0, 6)" :key="chord.name">
          <span class="key-chord-name">{{ chord.name }}</span>
          <span class="key-chord-count">×{{ chord.count }}</span>
          <span :class="['key-chord-tag', { outside: !chord.in_key }]">
            {{ chord.in_key ? 'in key' : 'outside' }}
          </span>
        </li>
      </ul>
      <AppNotice v-if="keyError" type="error" :message="keyError" />
      <div class="key-panel-actions">
        <button class="btn-primary" :disabled="applyingKey" @click="applySuggestedKey">
          {{ applyingKey ? 'Applying...' : 'Use as song key' }}
        </button>
        <button class="btn-secondary" @click="closeKeyPanel">Cancel</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.key-suggestion {
  margin-bottom: 0.75rem;
  background: var(--surface);
  border: 1px solid var(--accent);
  border-radius: 4px;
  font-size: 0.85rem;
  color: var(--text);
  overflow: hidden;
}
.key-suggestion strong {
  color: var(--accent);
}
.key-suggestion-toggle {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  width: 100%;
  padding: 0.5rem 0.75rem;
  background: none;
  border: none;
  color: var(--text);
  font: inherit;
  font-size: 0.85rem;
  text-align: left;
  cursor: pointer;
}
.key-suggestion-toggle:hover {
  background: var(--hover);
}
.key-suggestion-toggle:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: -2px;
}
.key-details {
  margin-left: auto;
  color: var(--accent);
  white-space: nowrap;
}
.confidence {
  color: var(--text-muted);
  font-size: 0.8rem;
}
.key-panel {
  padding: 0.5rem 0.75rem 0.75rem;
  border-top: 1px solid var(--border);
}
.key-panel:focus {
  outline: none;
}
.key-panel h2 {
  margin: 0 0 0.25rem;
  font-size: 1rem;
}
.key-panel h3 {
  margin: 0.75rem 0 0.35rem;
  font-size: 0.9rem;
}
.key-method,
.key-scale {
  margin: 0.25rem 0;
  color: var(--text-muted);
  font-size: 0.82rem;
}
.key-evidence {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 0.2rem;
}
.key-evidence li {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  font-size: 0.82rem;
}
.key-chord-name {
  min-width: 3rem;
  font-weight: 600;
}
.key-chord-count {
  color: var(--text-muted);
}
.key-chord-tag {
  font-size: 0.7rem;
  padding: 0.05rem 0.3rem;
  border-radius: 3px;
  background: var(--hover);
  color: var(--accent);
}
.key-chord-tag.outside {
  color: #e05252;
}
.key-panel-actions {
  display: flex;
  gap: 0.5rem;
  margin-top: 0.75rem;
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
.btn-primary {
  padding: 0.4rem 0.8rem;
  background: var(--accent);
  color: #fff;
  border: none;
  border-radius: 4px;
  cursor: pointer;
  font-size: 0.85rem;
}
.btn-primary:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}
</style>
