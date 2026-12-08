<script setup lang="ts">
import { computed } from 'vue'
import type { SongResponse, SongSource } from '../api/songs'

const props = defineProps<{
  song: SongResponse
  sources: SongSource[]
}>()

const source = computed(() => props.sources[0] ?? null)

function sourceLabel(source: SongSource): string {
  if (!source.source_url) return source.source_type
  try {
    return new URL(source.source_url).hostname
  } catch {
    return source.source_type
  }
}

// Imported URLs come from outside, so only web links become clickable.
function sourceHref(source: SongSource): string | null {
  return source.source_url && /^https?:\/\//i.test(source.source_url) ? source.source_url : null
}
</script>

<template>
  <div class="version-info">
    <span>Version {{ song.version }}</span>
    <span>Updated {{ new Date(song.updated_at).toLocaleDateString() }}</span>
    <span v-if="source" class="song-source">
      Imported from
      <a
        v-if="sourceHref(source)"
        :href="sourceHref(source) ?? undefined"
        target="_blank"
        rel="noopener noreferrer"
        >{{ sourceLabel(source) }}</a
      >
      <template v-else>{{ source.source_type }}</template>
      · {{ new Date(source.fetched_at).toLocaleDateString() }}
    </span>
  </div>
</template>

<style scoped>
.version-info {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem 1rem;
  font-size: 0.8rem;
  color: var(--text-muted);
  padding-top: 1rem;
  border-top: 1px solid var(--border);
}
.song-source a {
  color: inherit;
  text-decoration: underline;
}
@media print {
  .version-info {
    display: none !important;
  }
}
</style>
