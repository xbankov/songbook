<script setup lang="ts">
import { computed, ref } from 'vue'
import { useTuner } from '../composables/useTuner'
import { noteToFrequency, nearestString, TUNER_PRESETS } from '../utils/tuner'

const {
  status,
  error,
  frequency,
  note,
  cents,
  hasSignal,
  a4,
  isSupported,
  setA4,
  start,
  stop,
} = useTuner()

const preset = ref('chromatic')
const activePreset = computed(
  () => TUNER_PRESETS.find((item) => item.id === preset.value) ?? TUNER_PRESETS[0],
)
const strings = computed(() =>
  activePreset.value.notes.map((name) => ({
    note: name,
    frequency: noteToFrequency(name, a4.value),
  })),
)
const closest = computed(() =>
  nearestString(frequency.value, activePreset.value.notes, a4.value),
)
const needle = computed(() => Math.max(-50, Math.min(50, cents.value ?? 0)))
const gaugeClass = computed(() => {
  if (cents.value === null) return ''
  if (Math.abs(cents.value) <= 1) return 'in-tune'
  return cents.value > 0 ? 'sharp' : 'flat'
})
const centsLabel = computed(() => {
  if (cents.value === null) return ''
  if (Math.abs(cents.value) <= 1) return 'In tune'
  return `${cents.value > 0 ? '+' : ''}${cents.value.toFixed(1)} cents`
})

function updateA4(event: Event) {
  setA4(Number((event.target as HTMLInputElement).value))
}
</script>

<template>
  <section class="tool-card" aria-labelledby="tuner-title">
    <div class="tool-heading">
      <div>
        <h2 id="tuner-title">Tuner</h2>
        <p>YIN pitch detection with a chromatic or instrument-specific reference.</p>
      </div>
      <span class="tool-badge">Microphone</span>
    </div>

    <p v-if="!isSupported" class="tool-error" role="alert">
      This browser does not support microphone audio, so the tuner cannot start.
    </p>

    <div class="tuner-controls">
      <label class="tuner-control" for="tuner-preset">
        <span>Instrument</span>
        <select id="tuner-preset" v-model="preset">
          <option v-for="item in TUNER_PRESETS" :key="item.id" :value="item.id">
            {{ item.label }}
          </option>
        </select>
      </label>
      <label class="tuner-control" for="tuner-a4">
        <span>A4 reference</span>
        <input
          id="tuner-a4"
          :value="a4"
          type="number"
          min="430"
          max="450"
          step="0.5"
          @change="updateA4"
          @blur="updateA4"
          @keydown.enter="updateA4"
        />
        <span class="unit">Hz</span>
      </label>
    </div>

    <div v-if="status === 'idle'" class="tuner-idle">
      <p class="tuner-intro">
        The microphone is only active while the tuner is running. Nothing is recorded or
        stored.
      </p>
      <button class="btn-primary" type="button" :disabled="!isSupported" @click="start">
        Start tuner
      </button>
    </div>

    <div v-else-if="status === 'requesting'" class="tuner-requesting" role="status">
      <p>Waiting for microphone permission…</p>
      <button class="btn-secondary" type="button" @click="stop">Cancel</button>
    </div>

    <div v-else-if="status === 'denied' || status === 'error'" class="tuner-problem">
      <p class="tool-error" role="alert">{{ error }}</p>
      <button class="btn-secondary" type="button" @click="start">Try again</button>
    </div>

    <div v-else-if="status === 'listening'" class="tuner-live">
      <div class="tuner-readout" role="status" aria-live="polite">
        <template v-if="hasSignal">
          <span class="tuner-note">{{ note }}</span>
          <span class="tuner-frequency">{{ frequency?.toFixed(1) }} Hz</span>
          <span class="tuner-cents" :class="gaugeClass">{{ centsLabel }}</span>
        </template>
        <span v-else class="tuner-waiting">Listening… play a note</span>
      </div>

      <div class="tuner-gauge" :class="gaugeClass" aria-hidden="true">
        <div class="gauge-track">
          <div class="gauge-center" />
          <div class="gauge-needle" :style="{ left: `${50 + needle}%` }" />
        </div>
        <div class="gauge-labels">
          <span>-50</span>
          <span>0</span>
          <span>+50</span>
        </div>
      </div>

      <div class="tuner-actions">
        <button class="btn-secondary" type="button" @click="stop">Stop tuner</button>
      </div>
    </div>

    <div v-if="strings.length" class="tuner-strings" aria-label="Target strings">
      <span
        v-for="string in strings"
        :key="string.note"
        class="tuner-string"
        :class="{ active: closest === string.note }"
      >
        {{ string.note }}
      </span>
    </div>

    <p class="tuner-hint">
      Play one note at a time. The needle is centred when the note is within one cent of
      the reference.
    </p>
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
.tuner-controls {
  display: flex;
  flex-wrap: wrap;
  gap: 1rem;
  margin-top: 1rem;
}
.tuner-control {
  display: inline-flex;
  align-items: center;
  gap: 0.4rem;
  font-size: 0.85rem;
  color: var(--text-muted);
}
.tuner-control select,
.tuner-control input {
  padding: 0.25rem 0.4rem;
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: 4px;
  color: var(--text);
}
.tuner-control input {
  width: 5rem;
}
.unit {
  font-size: 0.75rem;
}
.tuner-intro {
  margin: 0 0 0.85rem;
  color: var(--text-muted);
  font-size: 0.85rem;
}
.tuner-idle,
.tuner-requesting,
.tuner-problem {
  margin-top: 1rem;
}
.tuner-requesting {
  color: var(--text-muted);
  font-size: 0.9rem;
}
.tuner-problem .tool-error {
  margin: 0 0 0.75rem;
}
.tuner-live {
  margin-top: 0.5rem;
}
.tuner-readout {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 0.15rem;
  min-height: 6rem;
}
.tuner-note {
  color: var(--accent);
  font-size: 4rem;
  font-weight: 700;
  line-height: 1;
  font-variant-numeric: tabular-nums;
}
.tuner-frequency {
  color: var(--text-muted);
  font-size: 0.9rem;
  font-variant-numeric: tabular-nums;
}
.tuner-cents {
  font-size: 0.95rem;
  font-weight: 600;
}
.tuner-cents.in-tune {
  color: var(--accent);
}
.tuner-cents.sharp,
.tuner-cents.flat {
  color: var(--danger);
}
.tuner-waiting {
  color: var(--text-muted);
  font-size: 1rem;
}
.tuner-gauge {
  max-width: 420px;
  margin: 0.5rem auto 1rem;
}
.gauge-track {
  position: relative;
  height: 10px;
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: 999px;
}
.gauge-center {
  position: absolute;
  top: -4px;
  left: 50%;
  width: 2px;
  height: 18px;
  background: var(--border);
  transform: translateX(-50%);
}
.gauge-needle {
  position: absolute;
  top: -5px;
  width: 3px;
  height: 20px;
  background: var(--danger);
  border-radius: 2px;
  transform: translateX(-50%);
  transition: left 60ms linear;
}
.tuner-gauge.in-tune .gauge-needle {
  background: var(--accent);
}
.gauge-labels {
  display: flex;
  justify-content: space-between;
  margin-top: 0.35rem;
  color: var(--text-muted);
  font-size: 0.7rem;
}
.tuner-strings {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 0.4rem;
  margin-bottom: 1rem;
}
.tuner-string {
  padding: 0.25rem 0.55rem;
  border: 1px solid var(--border);
  border-radius: 999px;
  color: var(--text-muted);
  font-size: 0.8rem;
}
.tuner-string.active {
  border-color: var(--accent);
  color: var(--accent);
  font-weight: 700;
}
.tuner-actions {
  display: flex;
  justify-content: center;
}
.btn-primary,
.btn-secondary {
  padding: 0.45rem 0.9rem;
  border-radius: 4px;
  cursor: pointer;
  font-size: 0.85rem;
}
.btn-primary {
  background: var(--accent);
  color: #1a1a1a;
  border: 1px solid var(--accent);
  font-weight: 700;
}
.btn-primary:disabled {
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
.tuner-hint {
  margin: 0.85rem 0 0;
  color: var(--text-muted);
  font-size: 0.78rem;
}
@media (max-width: 560px) {
  .tool-heading {
    flex-direction: column;
  }
  .tuner-controls {
    flex-direction: column;
    gap: 0.5rem;
  }
}
</style>
