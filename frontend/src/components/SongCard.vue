<script setup lang="ts">
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import type { SongResponse } from '../api/songs'

const props = defineProps<{ song: SongResponse; selected: boolean }>()

const router = useRouter()

defineEmits<{
  'toggle-select': []
  remove: []
}>()

// Only difficulty and genre are useful at a glance in the list.
const shownTags = computed(() =>
  (props.song.tags ?? []).filter((t) => t.startsWith('difficulty:') || t.startsWith('genre:')),
)
</script>

<template>
  <div class="song-card" @click="router.push(`/songs/${song.id}`)">
    <div class="song-card-info">
      <h3>{{ song.title }}</h3>
      <p>{{ song.artist }}</p>
      <div v-if="song.tags?.length" class="song-tags">
        <span v-for="tag in shownTags" :key="tag" class="tag">
          {{ tag.replace(':', ': ') }}
        </span>
      </div>
    </div>
    <div class="song-card-meta">
      <input
        type="checkbox"
        class="song-select"
        :checked="selected"
        @click.stop="$emit('toggle-select')"
        title="Select song"
      />
      <span class="badge">v{{ song.version }}</span>
      <button @click.stop="$emit('remove')" class="btn-danger-sm" title="Delete">×</button>
    </div>
  </div>
</template>

<style scoped>
.song-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0.75rem 1rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 6px;
  cursor: pointer;
  transition: border-color 0.15s;
}
.song-card:hover {
  border-color: var(--accent);
}
.song-card-info h3 {
  margin: 0;
  font-size: 1rem;
}
.song-card-info p {
  margin: 0.2rem 0 0;
  font-size: 0.85rem;
  color: var(--text-muted);
}
.song-tags {
  display: flex;
  gap: 0.25rem;
  flex-wrap: wrap;
  margin-top: 0.25rem;
}
.tag {
  font-size: 0.7rem;
  color: var(--text-muted);
  background: var(--bg);
  border: 1px solid var(--border);
  padding: 0.1rem 0.35rem;
  border-radius: 3px;
}
.song-card-meta {
  display: flex;
  align-items: center;
  gap: 0.5rem;
}
.song-select {
  cursor: pointer;
}
.badge {
  font-size: 0.75rem;
  padding: 0.15rem 0.4rem;
  background: var(--hover);
  border-radius: 3px;
  color: var(--text-muted);
}
.btn-danger-sm {
  background: none;
  border: none;
  color: #e74c3c;
  font-size: 1.2rem;
  cursor: pointer;
  padding: 0 0.25rem;
}
</style>
