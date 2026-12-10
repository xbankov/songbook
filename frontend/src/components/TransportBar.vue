<script setup lang="ts">
import type { AlphaTabPlayer } from '../composables/useAlphaTab'

const props = defineProps<{ player: AlphaTabPlayer }>()

// The refs are edited in place: the player object is shared with the page,
// which owns the score and the other controls.
const {
  playing,
  playerReady,
  positionLabel,
  position,
  duration,
  playbackSpeed,
  masterVolume,
  looping,
  tracks,
  selectedTrack,
  appliedSpeed,
  appliedVolume,
  appliedLooping,
  appliedTrack,
  appliedPosition,
  togglePlay,
  stop,
  seek,
  selectTrack,
} = props.player
</script>

<template>
  <div class="player-controls">
    <button class="btn-primary" type="button" :disabled="!playerReady" @click="togglePlay">
      {{ playing ? 'Pause' : 'Play' }}
    </button>
    <button class="btn-secondary" type="button" @click="stop">Stop</button>
    <span class="player-time">{{ positionLabel }}</span>
    <span v-if="!playerReady" class="player-hint" role="status">Loading the soundfont…</span>
  </div>
  <div
    class="playback-settings"
    :data-speed="appliedSpeed.toFixed(2)"
    :data-volume="appliedVolume.toFixed(2)"
    :data-loop="String(appliedLooping)"
    :data-track="appliedTrack"
    :data-position="Math.round(appliedPosition)"
  >
    <label v-if="tracks.length > 1" class="setting">
      <span>Track</span>
      <select
        v-model.number="selectedTrack"
        class="track-select"
        aria-label="Track"
        @change="selectTrack(selectedTrack)"
      >
        <option v-for="track in tracks" :key="track.index" :value="track.index">
          {{ track.name }}
        </option>
      </select>
    </label>
    <label class="setting">
      <span>Seek</span>
      <input
        v-model.number="position"
        type="range"
        min="0"
        :max="duration || 0"
        step="100"
        :disabled="!duration"
        aria-label="Seek"
        @input="seek"
      />
      <span class="setting-value">{{ positionLabel }}</span>
    </label>
    <label class="setting">
      <span>Speed</span>
      <input
        v-model.number="playbackSpeed"
        type="range"
        min="0.5"
        max="1.5"
        step="0.05"
        aria-label="Playback speed"
      />
      <span class="setting-value">{{ Math.round(playbackSpeed * 100) }}%</span>
    </label>
    <label class="setting">
      <span>Volume</span>
      <input
        v-model.number="masterVolume"
        type="range"
        min="0"
        max="1"
        step="0.05"
        aria-label="Master volume"
      />
      <span class="setting-value">{{ Math.round(masterVolume * 100) }}%</span>
    </label>
    <label class="setting setting-check">
      <input v-model="looping" type="checkbox" />
      Loop
    </label>
  </div>
</template>

<style scoped>
.player-controls {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 0.5rem 0.75rem;
}
.player-time {
  color: var(--text-muted);
  font-variant-numeric: tabular-nums;
  font-size: 0.85rem;
}
.player-hint {
  color: var(--text-muted);
  font-size: 0.85rem;
}
.playback-settings {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem 1rem;
}
.setting {
  display: flex;
  align-items: center;
  gap: 0.4rem;
  color: var(--text-muted);
  font-size: 0.8rem;
}
.setting input[type='range'] {
  width: 7rem;
  accent-color: var(--accent);
}
.setting-value {
  min-width: 2.5rem;
  text-align: right;
  font-variant-numeric: tabular-nums;
}
.setting-check {
  gap: 0.3rem;
}
.setting-check input {
  accent-color: var(--accent);
}
.track-select {
  padding: 0.2rem 0.35rem;
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: 4px;
  color: var(--text);
  font-size: 0.8rem;
}
.btn-primary,
.btn-secondary {
  border-radius: 4px;
  cursor: pointer;
  font-family: inherit;
  font-size: 0.9rem;
  padding: 0.45rem 0.9rem;
}
.btn-primary {
  border: 1px solid var(--accent);
  background: var(--accent);
  color: #000;
  font-weight: 600;
}
.btn-primary:disabled {
  cursor: not-allowed;
  opacity: 0.55;
}
.btn-secondary {
  border: 1px solid var(--border);
  background: transparent;
  color: var(--text);
}
.btn-secondary:hover,
.btn-primary:not(:disabled):hover {
  filter: brightness(1.1);
}
</style>
