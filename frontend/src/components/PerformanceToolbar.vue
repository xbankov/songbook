<script setup lang="ts">
defineProps<{
  autoScroll: boolean
  scrollSpeed: number
}>()

defineEmits<{
  exit: []
  step: [delta: number]
  font: [delta: number]
  'toggle-scroll': []
  speed: [delta: number]
}>()
</script>

<template>
  <div class="play-toolbar" role="group" aria-label="Performance controls">
    <button
      class="play-btn"
      title="Exit performance mode"
      aria-label="Exit performance mode"
      @click="$emit('exit')"
    >
      ✕
    </button>
    <button
      class="play-btn"
      title="Previous line"
      aria-label="Previous line"
      @click="$emit('step', -1)"
    >
      ▲
    </button>
    <button class="play-btn" title="Next line" aria-label="Next line" @click="$emit('step', 1)">
      ▼
    </button>
    <span class="spacer" />
    <button
      class="play-btn"
      title="Smaller text"
      aria-label="Smaller text"
      @click="$emit('font', -0.1)"
    >
      A−
    </button>
    <button
      class="play-btn"
      title="Larger text"
      aria-label="Larger text"
      @click="$emit('font', 0.1)"
    >
      A+
    </button>
    <button
      :class="['play-btn', { active: autoScroll }]"
      title="Auto-scroll"
      :aria-pressed="autoScroll"
      @click="$emit('toggle-scroll')"
    >
      {{ autoScroll ? 'Stop' : 'Scroll' }}
    </button>
    <template v-if="autoScroll">
      <button class="play-btn" title="Slower" aria-label="Slower" @click="$emit('speed', -0.1)">
        −
      </button>
      <span class="speed">{{ scrollSpeed.toFixed(1) }}</span>
      <button class="play-btn" title="Faster" aria-label="Faster" @click="$emit('speed', 0.1)">
        +
      </button>
    </template>
  </div>
</template>

<style scoped>
.play-toolbar {
  position: sticky;
  top: 0;
  z-index: 1;
  display: flex;
  align-items: center;
  gap: 0.35rem;
  flex-wrap: wrap;
  padding: 0.5rem 0;
  background: var(--bg);
  border-bottom: 1px solid var(--border);
  margin-bottom: 1rem;
}
.spacer {
  flex: 1;
}
.play-btn {
  min-width: 2.4rem;
  min-height: 2.4rem;
  padding: 0.3rem 0.6rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 6px;
  color: var(--text);
  font-size: 1rem;
  cursor: pointer;
}
.play-btn.active {
  background: var(--accent);
  border-color: var(--accent);
  color: #000;
}
.speed {
  min-width: 2rem;
  text-align: center;
  color: var(--text-muted);
}
</style>
