<script setup lang="ts">
import type { SongVersion } from '../api/songs'

defineProps<{
  versions: SongVersion[]
  loading: boolean
  // The version being restored; every restore button waits for it.
  restoring: number | null
  favorites: number[]
}>()

defineEmits<{
  favorite: [version: SongVersion]
  link: [version: SongVersion]
  fork: [version: SongVersion]
  restore: [version: SongVersion]
}>()
</script>

<template>
  <div class="history-panel">
    <h2>Version history</h2>
    <div v-if="loading" class="history-loading">Loading...</div>
    <div v-else class="history-list">
      <div v-for="v in versions" :key="v.id" class="history-row">
        <div class="history-info">
          <strong>v{{ v.version }}</strong>
          <span>by {{ v.author }}</span>
          <span>{{ new Date(v.created_at).toLocaleString() }}</span>
        </div>
        <div class="history-actions">
          <button
            class="btn-secondary"
            :title="favorites.includes(v.version) ? 'Remove favourite' : 'Favourite'"
            @click="$emit('favorite', v)"
          >
            {{ favorites.includes(v.version) ? '★' : '☆' }}
          </button>
          <button class="btn-secondary" @click="$emit('link', v)">Link</button>
          <button class="btn-secondary" @click="$emit('fork', v)">Fork</button>
          <button class="btn-secondary" :disabled="restoring !== null" @click="$emit('restore', v)">
            {{ restoring === v.version ? 'Restoring...' : 'Restore' }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.history-panel {
  margin-bottom: 1rem;
  padding: 0.75rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 6px;
}
.history-panel h2 {
  margin: 0 0 0.5rem;
  font-size: 0.95rem;
}
.history-loading {
  color: var(--text-muted);
  font-size: 0.85rem;
}
.history-list {
  display: flex;
  flex-direction: column;
  gap: 0.35rem;
}
.history-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
  padding: 0.35rem 0;
  border-top: 1px solid var(--border);
}
.history-info {
  display: flex;
  gap: 0.75rem;
  align-items: baseline;
  font-size: 0.85rem;
}
.history-info span {
  color: var(--text-muted);
  font-size: 0.8rem;
}
.history-actions {
  display: flex;
  gap: 0.25rem;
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
</style>
