<script setup lang="ts">
import { computed } from 'vue'
import CircleOfFifths from '../components/CircleOfFifths.vue'
import Tuner from '../components/Tuner.vue'
import { useMetronome } from '../composables/useMetronome'
import { useTuner } from '../composables/useTuner'
import { MAX_BEATS, MAX_BPM, MIN_BEATS, MIN_BPM } from '../utils/metronome'
import { formatCents, TUNER_PRESETS } from '../utils/tuner'

const {
  bpm,
  beats,
  accent,
  volume,
  isRunning,
  activeBeat,
  isSupported,
  error,
  persistenceError,
  setBpm,
  nudgeBpm,
  setVolume,
  tap,
  toggle,
} = useMetronome()

const bpmSlider = computed({
  get: () => bpm.value,
  set: (value: number) => setBpm(value),
})

const volumeSlider = computed({
  get: () => volume.value,
  set: (value: number) => setVolume(value),
})

const beatDots = computed(() => Array.from({ length: beats.value }, (_, index) => index))
const beatOptions = Array.from({ length: MAX_BEATS - MIN_BEATS + 1 }, (_, index) => MIN_BEATS + index)

const {
  isListening: tunerListening,
  reading: tunerReading,
  error: tunerError,
  a4,
  presetId,
  preset: tunerPreset,
  note: tunerNote,
  cents: tunerCents,
  frequency: tunerFrequency,
  closestString,
  isSupported: tunerSupported,
  toggle: toggleTuner,
  setA4,
  setPreset,
} = useTuner()

const a4Input = computed({
  get: () => a4.value,
  set: (value: number) => setA4(value),
})
</script>

<template>
  <section class="tools">
    <header class="tools-header">
      <h1>Practice tools</h1>
      <p>Small helpers that run in your browser and keep working offline.</p>
    </header>

    <section class="tool-card" aria-labelledby="metronome-title">
      <div class="tool-heading">
        <div>
          <h2 id="metronome-title">Metronome</h2>
          <p>Web Audio keeps the beat steady even when the tab is in the background.</p>
        </div>
        <span class="tool-badge">Offline</span>
      </div>

      <p v-if="!isSupported" class="tool-error" role="alert">
        This browser does not support the Web Audio API, so the metronome cannot play.
      </p>
      <p v-if="error" class="tool-error" role="alert">{{ error }}</p>

      <div class="tempo">
        <span class="tempo-value">{{ bpm }}</span>
        <span class="tempo-unit">BPM</span>
      </div>

      <div class="beat-dots" aria-hidden="true">
        <span
          v-for="beat in beatDots"
          :key="beat"
          class="beat-dot"
          :class="{ active: activeBeat === beat, accent: beat === 0 && accent }"
        />
      </div>

      <div class="controls">
        <div class="control-row">
          <label for="metronome-tempo">Tempo</label>
          <input
            id="metronome-tempo"
            v-model.number="bpmSlider"
            class="range"
            type="range"
            :min="MIN_BPM"
            :max="MAX_BPM"
            step="1"
          />
          <input
            :value="bpm"
            class="number"
            type="number"
            aria-label="Tempo (BPM)"
            :min="MIN_BPM"
            :max="MAX_BPM"
            step="1"
            @change="setBpm(Number(($event.target as HTMLInputElement).value))"
          />
        </div>

        <div class="control-row">
          <label for="metronome-beats">Beats per measure</label>
          <select id="metronome-beats" v-model.number="beats" class="select">
            <option v-for="count in beatOptions" :key="count" :value="count">{{ count }}</option>
          </select>
          <label class="checkbox">
            <input v-model="accent" type="checkbox" />
            Accent beat 1
          </label>
        </div>

        <div class="control-row">
          <label for="metronome-volume">Volume</label>
          <input
            id="metronome-volume"
            v-model.number="volumeSlider"
            class="range"
            type="range"
            min="0"
            max="1"
            step="0.05"
          />
          <span class="volume-value">{{ Math.round(volume * 100) }}%</span>
        </div>
      </div>

      <div class="actions">
        <button
          class="btn-primary start-btn"
          type="button"
          :aria-pressed="isRunning"
          :disabled="!isSupported"
          @click="toggle"
        >
          {{ isRunning ? 'Stop' : 'Start' }}
        </button>
        <button class="btn-secondary" type="button" @click="tap">Tap tempo</button>
        <button class="btn-secondary" type="button" @click="nudgeBpm(-5)">−5</button>
        <button class="btn-secondary" type="button" @click="nudgeBpm(5)">+5</button>
      </div>

      <p class="tool-hint" role="status" aria-live="polite">
        {{ isRunning ? `Running at ${bpm} BPM` : 'Stopped' }}.
        {{
          persistenceError
            ? 'Settings could not be saved on this device.'
            : 'Settings are saved on this device.'
        }}
      </p>
    </section>

    <Tuner />

    <section class="tool-card" aria-labelledby="tab-player-title">
      <div class="tool-heading">
        <div>
          <h2 id="tab-player-title">Guitar Pro tab player</h2>
          <p>Open a GP3–GP8 file, pick a track, and play it. Multi-track files start with every track unmuted and a mixer.</p>
        </div>
        <span class="tool-badge">Local only</span>
      </div>
      <p class="tool-hint">
        Renders notation and tablature with alphaTab and a bundled general-MIDI soundfont. The
        file is not uploaded.
      </p>
      <router-link class="btn-primary tool-link" to="/tools/tab-player">Open tab player</router-link>
    </section>

    <section class="tool-card" aria-labelledby="tuner-title">
      <div class="tool-heading">
        <div>
          <h2 id="tuner-title">Tuner</h2>
          <p>Chromatic microphone tuner with instrument presets and an adjustable A4.</p>
        </div>
        <span class="tool-badge">Microphone</span>
      </div>

      <p v-if="!tunerSupported" class="tool-error" role="alert">
        This browser does not support microphone pitch detection.
      </p>
      <p v-if="tunerError" class="tool-error" role="alert">{{ tunerError }}</p>

      <div class="tuner-display" aria-live="polite">
        <span class="tuner-note">{{ tunerNote || '—' }}</span>
        <span class="tuner-cents">
          {{ tunerReading ? formatCents(tunerCents) : tunerListening ? 'No signal' : 'Stopped' }}
        </span>
        <span v-if="tunerReading" class="tuner-frequency">
          {{ tunerFrequency.toFixed(1) }} Hz
        </span>
      </div>

      <div class="tuner-needle" aria-hidden="true">
        <span :style="{ left: `${50 + Math.max(-50, Math.min(50, tunerCents)) / 2}%` }" />
      </div>

      <div class="controls">
        <div class="control-row">
          <label for="tuner-preset">Instrument</label>
          <select
            id="tuner-preset"
            :value="presetId"
            class="select tuner-preset"
            @change="setPreset(($event.target as HTMLSelectElement).value)"
          >
            <option v-for="item in TUNER_PRESETS" :key="item.id" :value="item.id">
              {{ item.name }}
            </option>
          </select>
          <label for="tuner-a4">A4</label>
          <input
            id="tuner-a4"
            v-model.number="a4Input"
            class="number"
            type="number"
            min="430"
            max="450"
            step="1"
            aria-label="A4 reference frequency"
          />
        </div>
      </div>

      <p v-if="tunerPreset.notes.length" class="tuner-strings">
        Strings: {{ tunerPreset.notes.join(' · ') }}
        <template v-if="closestString"> · closest {{ closestString }}</template>
      </p>

      <div class="actions">
        <button
          class="btn-primary start-btn"
          type="button"
          :disabled="!tunerSupported"
          :aria-pressed="tunerListening"
          @click="toggleTuner"
        >
          {{ tunerListening ? 'Stop' : 'Start' }}
        </button>
      </div>

      <p class="tool-hint">
        The microphone starts only when you press Start. Audio is analysed in the browser and is
        never recorded or stored.
      </p>
    </section>

    <CircleOfFifths />
  </section>
</template>

<style scoped>
.tools {
  display: flex;
  flex-direction: column;
  gap: 1rem;
}
.tools-header h1 {
  margin: 0 0 0.25rem;
  font-size: 1.5rem;
}
.tools-header p {
  margin: 0;
  color: var(--text-muted);
}
.tool-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 1.25rem;
}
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
.tool-error {
  color: var(--danger);
  font-size: 0.85rem;
}
.tempo {
  display: flex;
  align-items: baseline;
  justify-content: center;
  gap: 0.35rem;
  margin: 1.25rem 0 0.75rem;
}
.tempo-value {
  font-size: 3.5rem;
  font-weight: 700;
  line-height: 1;
  font-variant-numeric: tabular-nums;
}
.tempo-unit {
  color: var(--text-muted);
  font-size: 0.85rem;
  font-weight: 600;
  letter-spacing: 0.08em;
}
.beat-dots {
  display: flex;
  justify-content: center;
  gap: 0.5rem;
  min-height: 1rem;
  margin-bottom: 1.25rem;
}
.beat-dot {
  width: 0.65rem;
  height: 0.65rem;
  border-radius: 50%;
  background: var(--border);
  transition: background 80ms ease, transform 80ms ease;
}
.beat-dot.accent {
  border: 1px solid var(--accent);
}
.beat-dot.active {
  background: var(--accent);
  transform: scale(1.35);
}
.controls {
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
}
.control-row {
  display: grid;
  grid-template-columns: 9.5rem minmax(0, 1fr) auto;
  align-items: center;
  gap: 0.75rem;
}
.control-row label {
  font-size: 0.85rem;
  color: var(--text-muted);
}
.range {
  width: 100%;
  accent-color: var(--accent);
}
.number,
.select {
  width: 5.5rem;
  padding: 0.3rem 0.4rem;
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: 4px;
  color: var(--text);
}
.select {
  width: 4rem;
}
.checkbox {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
  white-space: nowrap;
}
.checkbox input {
  accent-color: var(--accent);
}
.volume-value {
  font-size: 0.8rem;
  color: var(--text-muted);
  font-variant-numeric: tabular-nums;
  min-width: 2.5rem;
  text-align: right;
}
.actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  margin-top: 1rem;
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
.start-btn {
  min-width: 5rem;
}
.tool-hint {
  margin: 0.85rem 0 0;
  color: var(--text-muted);
  font-size: 0.8rem;
}
.tool-link {
  display: inline-block;
  margin-top: 1rem;
  text-decoration: none;
}
.tuner-display {
  display: flex;
  align-items: baseline;
  justify-content: center;
  gap: 0.5rem;
  margin: 1rem 0 0.5rem;
  min-height: 4rem;
}
.tuner-note {
  font-size: 3.5rem;
  font-weight: 700;
  line-height: 1;
  font-variant-numeric: tabular-nums;
}
.tuner-cents {
  color: var(--text-muted);
  font-size: 1rem;
  font-variant-numeric: tabular-nums;
}
.tuner-frequency {
  color: var(--text-muted);
  font-size: 0.85rem;
}
.tuner-needle {
  position: relative;
  height: 0.5rem;
  margin: 0.5rem 0 1rem;
  background: linear-gradient(90deg, var(--danger), var(--accent), var(--danger));
  border-radius: 999px;
  opacity: 0.7;
}
.tuner-needle span {
  position: absolute;
  top: -0.25rem;
  width: 0.25rem;
  height: 1rem;
  background: var(--text);
  border-radius: 2px;
  transform: translateX(-50%);
}
.tuner-preset {
  width: 8rem;
}
.tuner-strings {
  margin: 0.75rem 0 0;
  color: var(--text-muted);
  font-size: 0.8rem;
}
@media (max-width: 560px) {
  .tuner-note {
    font-size: 2.75rem;
  }
  .tuner-display {
    flex-wrap: wrap;
  }
}
@media (max-width: 560px) {
  .tool-card {
    padding: 1rem;
  }
  .tool-heading {
    flex-direction: column;
  }
  .control-row {
    grid-template-columns: 1fr auto;
  }
  .control-row label:first-child {
    grid-column: 1 / -1;
  }
  .tempo-value {
    font-size: 2.75rem;
  }
}
</style>
