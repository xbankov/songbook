<script setup lang="ts">
import { computed, ref } from 'vue'
import { useSettingsStore } from '../stores/settings'
import {
  formatInterval,
  intervalBetween,
  KEY_OPTIONS,
  MAJOR_KEYS,
  MINOR_KEYS,
  type KeyInfo,
} from '../utils/circleOfFifths'

const CENTER = 200
const OUTER_RADIUS = 180
const MIDDLE_RADIUS = 125
const INNER_RADIUS = 68
const SEGMENT_ANGLE = 30

function polar(radius: number, angle: number) {
  const radians = ((angle - 90) * Math.PI) / 180
  return {
    x: CENTER + radius * Math.cos(radians),
    y: CENTER + radius * Math.sin(radians),
  }
}

function segmentPath(index: number, inner: number, outer: number) {
  const start = index * SEGMENT_ANGLE - SEGMENT_ANGLE / 2
  const end = start + SEGMENT_ANGLE
  const startOuter = polar(outer, start)
  const endOuter = polar(outer, end)
  const endInner = polar(inner, end)
  const startInner = polar(inner, start)
  return [
    `M ${startOuter.x} ${startOuter.y}`,
    `A ${outer} ${outer} 0 0 1 ${endOuter.x} ${endOuter.y}`,
    `L ${endInner.x} ${endInner.y}`,
    `A ${inner} ${inner} 0 0 0 ${startInner.x} ${startInner.y}`,
    'Z',
  ].join(' ')
}

function labelPoint(index: number, inner: number, outer: number) {
  return polar((inner + outer) / 2, index * SEGMENT_ANGLE)
}

const majorLabels = MAJOR_KEYS.map((_, index) =>
  labelPoint(index, MIDDLE_RADIUS, OUTER_RADIUS),
)
const minorLabels = MINOR_KEYS.map((_, index) =>
  labelPoint(index, INNER_RADIUS, MIDDLE_RADIUS),
)

const settingsStore = useSettingsStore()
const selectedId = ref(MAJOR_KEYS[0].id)
const targetRoot = ref(MAJOR_KEYS[0].root)
const applying = ref(false)
const notice = ref('')
const error = ref('')
const allKeys = [...MAJOR_KEYS, ...MINOR_KEYS]

const selectedKey = computed(
  () => allKeys.find((key) => key.id === selectedId.value) ?? MAJOR_KEYS[0],
)
const interval = computed(() =>
  intervalBetween(selectedKey.value.root, targetRoot.value),
)
const intervalText = computed(() => {
  if (interval.value.shortest === 0) return 'Same key (0 semitones)'
  return `${formatInterval(interval.value.up)} or ${formatInterval(interval.value.down)} semitones`
})

function selectKey(key: KeyInfo) {
  selectedId.value = key.id
  targetRoot.value = key.root
  notice.value = ''
  error.value = ''
}

async function applyInterval() {
  applying.value = true
  notice.value = ''
  error.value = ''
  const applied = interval.value.shortest
  try {
    await settingsStore.setTranspose(applied)
    notice.value = `Global transpose set to ${formatInterval(applied)}.`
  } catch (err) {
    error.value =
      err instanceof Error ? err.message : 'Could not update the transpose setting'
  } finally {
    applying.value = false
  }
}

async function resetTranspose() {
  applying.value = true
  notice.value = ''
  error.value = ''
  try {
    await settingsStore.setTranspose(0)
    notice.value = 'Global transpose reset to 0.'
  } catch (err) {
    error.value =
      err instanceof Error ? err.message : 'Could not update the transpose setting'
  } finally {
    applying.value = false
  }
}
</script>

<template>
  <section class="tool-card circle-card" aria-labelledby="circle-title">
    <div class="tool-heading">
      <div>
        <h2 id="circle-title">Circle of fifths</h2>
        <p>Tap a key to see its relative key, signature and diatonic chords.</p>
      </div>
      <span class="tool-badge">Offline</span>
    </div>

    <div class="circle-layout">
      <svg
        class="circle-svg"
        viewBox="0 0 400 400"
        role="group"
        aria-label="Circle of fifths"
      >
        <g class="ring-major">
          <g
            v-for="(key, index) in MAJOR_KEYS"
            :key="key.id"
            class="segment"
            :class="{
              selected: selectedId === key.id,
              relative: selectedKey.relative === key.name,
            }"
            role="button"
            tabindex="0"
            :aria-label="`Select ${key.name}`"
            :aria-pressed="selectedId === key.id"
            @click="selectKey(key)"
            @keydown.enter.prevent="selectKey(key)"
            @keydown.space.prevent="selectKey(key)"
          >
            <path :d="segmentPath(index, MIDDLE_RADIUS, OUTER_RADIUS)" />
            <text
              :x="majorLabels[index].x"
              :y="majorLabels[index].y"
              class="segment-label"
            >
              {{ key.display }}
            </text>
          </g>
        </g>

        <g class="ring-minor">
          <g
            v-for="(key, index) in MINOR_KEYS"
            :key="key.id"
            class="segment"
            :class="{
              selected: selectedId === key.id,
              relative: selectedKey.relative === key.name,
            }"
            role="button"
            tabindex="0"
            :aria-label="`Select ${key.name}`"
            :aria-pressed="selectedId === key.id"
            @click="selectKey(key)"
            @keydown.enter.prevent="selectKey(key)"
            @keydown.space.prevent="selectKey(key)"
          >
            <path :d="segmentPath(index, INNER_RADIUS, MIDDLE_RADIUS)" />
            <text
              :x="minorLabels[index].x"
              :y="minorLabels[index].y"
              class="segment-label"
            >
              {{ key.display }}
            </text>
          </g>
        </g>

        <circle :cx="CENTER" :cy="CENTER" :r="INNER_RADIUS - 4" class="circle-core" />
        <text :x="CENTER" :y="CENTER - 6" class="center-key">
          {{ selectedKey.name }}
        </text>
        <text :x="CENTER" :y="CENTER + 14" class="center-mode">
          {{ selectedKey.mode }}
        </text>
      </svg>

      <div class="circle-details">
        <h3>{{ selectedKey.name }} <span>{{ selectedKey.mode }}</span></h3>
        <p class="key-facts">
          Relative: <strong>{{ selectedKey.relative }}</strong>
          <span class="dot-separator">·</span>
          {{ selectedKey.signature }}
        </p>

        <div class="degrees" aria-label="Diatonic chords">
          <div
            v-for="chord in selectedKey.chords"
            :key="chord.roman"
            class="degree"
          >
            <span class="roman">{{ chord.roman }}</span>
            <span class="chord-name">{{ chord.name }}</span>
          </div>
        </div>

        <div class="transpose-helper">
          <div class="transpose-row">
            <label for="circle-target">Transpose to</label>
            <select id="circle-target" v-model="targetRoot">
              <option v-for="note in KEY_OPTIONS" :key="note.value" :value="note.value">
                {{ note.label }}
              </option>
            </select>
          </div>
          <p class="interval-text">
            {{ selectedKey.root }} → {{ targetRoot }}: {{ intervalText }}
          </p>
          <div class="actions">
            <button
              class="btn-primary"
              type="button"
              :disabled="applying || interval.shortest === 0"
              @click="applyInterval"
            >
              Set global transpose
            </button>
            <button
              class="btn-secondary"
              type="button"
              :disabled="applying"
              @click="resetTranspose"
            >
              Reset
            </button>
            <router-link to="/songs" class="btn-secondary">Open songs</router-link>
          </div>
          <p class="helper-hint">
            Uses the same global transpose as the song view. It changes the display,
            not the saved songs.
          </p>
          <p v-if="notice" class="helper-notice" role="status">{{ notice }}</p>
          <p v-if="error" class="helper-error" role="alert">{{ error }}</p>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.tool-heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 1rem;
}
.tool-heading h2 {
  margin: 0 0 0.25rem;
  font-size: 1.15rem;
}
.tool-heading p {
  margin: 0;
  color: var(--text-muted);
  font-size: 0.85rem;
}
.tool-badge {
  flex: none;
  font-size: 0.7rem;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: var(--accent);
  border: 1px solid var(--border);
  border-radius: 999px;
  padding: 0.15rem 0.55rem;
}
.circle-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(220px, 0.85fr);
  align-items: center;
  gap: 1.5rem;
  margin-top: 1rem;
}
.circle-svg {
  display: block;
  width: 100%;
  max-width: 430px;
  height: auto;
  margin: 0 auto;
}
.segment {
  cursor: pointer;
  outline: none;
}
.segment path {
  fill: var(--surface);
  stroke: var(--border);
  stroke-width: 1;
  transition: fill 120ms ease, stroke 120ms ease;
}
.ring-minor .segment path {
  fill: var(--bg);
}
.segment:hover path,
.segment:focus-visible path {
  fill: var(--hover);
}
.segment.relative path {
  fill: var(--hover);
  stroke: var(--accent);
}
.segment.selected path {
  fill: var(--accent);
  stroke: var(--accent);
}
.segment-label {
  fill: var(--text);
  font-size: 11px;
  font-weight: 600;
  text-anchor: middle;
  dominant-baseline: middle;
  pointer-events: none;
  user-select: none;
}
.ring-minor .segment-label {
  font-size: 10px;
  font-weight: 500;
}
.segment.selected .segment-label {
  fill: #1a1a1a;
  font-weight: 700;
}
.circle-core {
  fill: var(--surface);
  stroke: var(--border);
  pointer-events: none;
}
.center-key {
  fill: var(--accent);
  font-size: 24px;
  font-weight: 700;
  text-anchor: middle;
  pointer-events: none;
}
.center-mode {
  fill: var(--text-muted);
  font-size: 10px;
  letter-spacing: 0.08em;
  text-anchor: middle;
  text-transform: uppercase;
  pointer-events: none;
}
.circle-details h3 {
  margin: 0 0 0.25rem;
  font-size: 1.2rem;
}
.circle-details h3 span {
  color: var(--text-muted);
  font-size: 0.8rem;
  font-weight: 500;
  text-transform: uppercase;
  letter-spacing: 0.05em;
}
.key-facts {
  margin: 0 0 0.85rem;
  color: var(--text-muted);
  font-size: 0.85rem;
}
.dot-separator {
  margin: 0 0.35rem;
}
.degrees {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0.35rem;
}
.degree {
  display: grid;
  grid-template-columns: 2.1rem minmax(0, 1fr);
  align-items: baseline;
  gap: 0.35rem;
  padding: 0.3rem 0.45rem;
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: 4px;
  font-size: 0.85rem;
}
.roman {
  color: var(--text-muted);
  font-size: 0.75rem;
}
.chord-name {
  font-weight: 600;
}
.transpose-helper {
  margin-top: 1rem;
  padding-top: 0.85rem;
  border-top: 1px solid var(--border);
}
.transpose-row {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  font-size: 0.85rem;
}
.transpose-row label {
  color: var(--text-muted);
}
.transpose-row select {
  padding: 0.25rem 0.4rem;
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: 4px;
  color: var(--text);
}
.interval-text {
  margin: 0.5rem 0;
  font-size: 0.85rem;
  font-variant-numeric: tabular-nums;
}
.actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
}
.btn-primary,
.btn-secondary {
  padding: 0.4rem 0.75rem;
  border-radius: 4px;
  cursor: pointer;
  font-size: 0.82rem;
  text-decoration: none;
}
.btn-primary {
  background: var(--accent);
  color: #1a1a1a;
  border: 1px solid var(--accent);
  font-weight: 700;
}
.btn-primary:disabled,
.btn-secondary:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.btn-secondary {
  background: var(--surface);
  color: var(--text);
  border: 1px solid var(--border);
}
.btn-secondary:hover,
.btn-primary:not(:disabled):hover {
  filter: brightness(1.05);
}
.helper-hint {
  margin: 0.6rem 0 0;
  color: var(--text-muted);
  font-size: 0.75rem;
}
.helper-notice {
  margin: 0.5rem 0 0;
  color: var(--accent);
  font-size: 0.8rem;
}
.helper-error {
  margin: 0.5rem 0 0;
  color: var(--danger);
  font-size: 0.8rem;
}
@media (max-width: 720px) {
  .circle-layout {
    grid-template-columns: 1fr;
  }
  .circle-svg {
    max-width: 360px;
  }
}
@media (max-width: 420px) {
  .degrees {
    grid-template-columns: 1fr;
  }
}
</style>
