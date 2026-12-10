<script setup lang="ts">
import { computed } from 'vue'

import type { AlphaTabPlayer } from '../composables/useAlphaTab'

const props = defineProps<{ player: AlphaTabPlayer }>()

const { tracks, muteCalls, soloCalls, lastMute, lastSolo, toggleMute, toggleSolo } = props.player

// Indexes of the muted and soloed tracks, shown as data attributes so the
// e2e tests can check what was sent to the player.
const mutedIndexes = computed(() =>
  tracks.value
    .filter((track) => track.muted)
    .map((track) => track.index)
    .join(','),
)
const soloIndexes = computed(() =>
  tracks.value
    .filter((track) => track.solo)
    .map((track) => track.index)
    .join(','),
)
</script>

<template>
  <div
    class="track-mixer"
    role="group"
    aria-label="Track mixer"
    :data-mute-calls="muteCalls"
    :data-solo-calls="soloCalls"
    :data-mutes="mutedIndexes"
    :data-solos="soloIndexes"
    :data-last-mute="lastMute ? `${lastMute.index}:${lastMute.muted}` : ''"
    :data-last-solo="lastSolo ? `${lastSolo.index}:${lastSolo.solo}` : ''"
  >
    <div v-for="track in tracks" :key="track.index" class="track-mixer-row">
      <span class="track-mixer-name">{{ track.name }}</span>
      <button
        class="mixer-btn"
        :class="{ active: track.muted }"
        type="button"
        :aria-pressed="track.muted"
        :aria-label="`Mute ${track.name}`"
        @click="toggleMute(track)"
      >
        Mute
      </button>
      <button
        class="mixer-btn"
        :class="{ active: track.solo }"
        type="button"
        :aria-pressed="track.solo"
        :aria-label="`Solo ${track.name}`"
        @click="toggleSolo(track)"
      >
        Solo
      </button>
    </div>
  </div>
</template>

<style scoped>
.track-mixer {
  display: flex;
  flex-direction: column;
  gap: 0.35rem;
}
.track-mixer-row {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  font-size: 0.8rem;
}
.track-mixer-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.mixer-btn {
  border: 1px solid var(--border);
  background: transparent;
  color: var(--text-muted);
  border-radius: 4px;
  padding: 0.15rem 0.45rem;
  font-size: 0.75rem;
  cursor: pointer;
}
.mixer-btn.active {
  border-color: var(--accent);
  background: var(--accent);
  color: #1a1a1a;
  font-weight: 700;
}
</style>
