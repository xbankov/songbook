<script setup lang="ts">
import { computed } from 'vue'
import { apiBase } from '../api/server'

const props = defineProps<{
  songId: string
  hasAudio: boolean
  recording: boolean
}>()

// The audio element loads its source itself, so it needs the full server address.
const audioSrc = computed(() => `${apiBase()}/api/songs/${props.songId}/audio`)

defineEmits<{
  record: []
  stop: []
  delete: []
}>()
</script>

<template>
  <div class="audio-section">
    <button v-if="!recording && !hasAudio" @click="$emit('record')" class="btn-secondary">
      Record Audio
    </button>
    <button v-if="recording" @click="$emit('stop')" class="btn-danger">Stop Recording</button>
    <template v-if="hasAudio">
      <audio :src="audioSrc" controls class="audio-player" preload="none"></audio>
      <button @click="$emit('delete')" class="btn-danger-sm" title="Delete audio">×</button>
    </template>
    <!-- Other media controls share the row, e.g. adding a video. -->
    <slot />
  </div>
</template>

<style scoped>
.audio-section {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem;
  min-width: 0;
  padding: 0.5rem 0.75rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 4px;
}
.audio-player {
  flex: 1;
  max-width: 300px;
  height: 36px;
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
.btn-danger {
  padding: 0.4rem 0.8rem;
  background: transparent;
  border: 1px solid #e74c3c;
  color: #e74c3c;
  border-radius: 4px;
  cursor: pointer;
  font-size: 0.85rem;
}
.btn-danger:hover {
  background: #e74c3c;
  color: #fff;
}
.btn-danger-sm {
  background: none;
  border: none;
  color: var(--danger);
  font-size: 1.2rem;
  cursor: pointer;
}
</style>
