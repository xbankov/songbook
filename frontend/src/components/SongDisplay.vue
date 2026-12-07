<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { useSettingsStore } from '../stores/settings'
import { useAutoScroll } from '../composables/useAutoScroll'
import { type ColumnLayout, twoColumnsFit, useColumnLayout } from '../composables/useColumnLayout'
import { getChordShape } from '../api/chords'
import { transposeChord } from '../utils/chords'
import ChordDiagram from './ChordDiagram.vue'

const settingsStore = useSettingsStore()

const props = defineProps<{
  chordpro: string
  title: string
  artist: string
  capo?: number
  songKey?: string | null
  suggestedKey?: string | null
  hideControls?: boolean
  hideSettingsControls?: boolean
  columnsOverride?: 1 | 2
  transposeOverride?: number
  /**
   * Semitones the chord shapes move for a capo other than the song's own.
   * The key and starting note are sounding pitches, so they do not move.
   */
  shapeShift?: number
  displayModeOverride?: 'above' | 'inline'
  /** Play view (#41): index of the highlighted line across all sections. */
  activeLine?: number | null
}>()

const emit = defineEmits<{
  /** A line was clicked; the index counts lines across all sections. */
  (e: 'line-select', index: number): void
}>()

const songDisplay = ref<HTMLElement | null>(null)

const {
  autoScroll,
  speed: scrollSpeed,
  toggle: toggleAutoScroll,
  changeSpeed: setSpeed,
} = useAutoScroll()

// One chord popover for the whole display (#142): only one can be open.
const activeChord = ref<string | null>(null)
const activeFrets = ref<number[] | undefined>(undefined)
const chordLoading = ref(false)
const chordError = ref('')
const chordPopover = ref<HTMLElement | null>(null)
const chordTrigger = ref<HTMLElement | null>(null)
const popoverStyle = ref<Record<string, string>>({})
let chordRequest = 0

const transpose = computed(() => settingsStore.transpose + (props.transposeOverride ?? 0))
const displayMode = computed(() => props.displayModeOverride ?? settingsStore.displayMode)
// Print keeps its own column choice: an override, else the saved setting.
const printDoubleColumn = computed(() => {
  if (props.columnsOverride === 1) return false
  if (props.columnsOverride === 2) return true
  return settingsStore.doubleColumn
})

// Screen layout (#197): per device, Auto by default; an override forces 1 or 2.
const { layout: columnLayout, setLayout: setColumnLayout } = useColumnLayout()
const requestedLayout = computed<ColumnLayout>(() => {
  if (props.columnsOverride === 1) return '1'
  if (props.columnsOverride === 2) return '2'
  return columnLayout.value
})
const layoutOptions: { value: ColumnLayout; label: string; title: string }[] = [
  { value: 'auto', label: 'Auto', title: 'Two columns only when they fit' },
  { value: '1', label: '1 col', title: 'One column' },
  { value: '2', label: '2 col', title: 'Two columns when the screen is wide enough' },
]

// Measured on screen: the song body width and one monospace character.
const songBody = ref<HTMLElement | null>(null)
const charProbe = ref<HTMLElement | null>(null)
const bodyWidth = ref(0)
const charWidth = ref(0)
const gapPx = ref(32)
let resizeObserver: ResizeObserver | null = null
let measureFrame: number | null = null

// Screen wrapping must not leak into print/PDF, which keeps whole lines and
// wraps them with its own print CSS (#197).
const printing = ref(false)
let printQuery: MediaQueryList | null = null
function onPrintChange(event: MediaQueryListEvent) {
  printing.value = event.matches
}
function onBeforePrint() {
  printing.value = true
}
function onAfterPrint() {
  printing.value = printQuery?.matches ?? false
}

function measure() {
  if (songBody.value) bodyWidth.value = songBody.value.clientWidth
  if (charProbe.value) {
    charWidth.value = charProbe.value.getBoundingClientRect().width / 10
  }
  const rem = parseFloat(getComputedStyle(document.documentElement).fontSize)
  if (Number.isFinite(rem) && rem > 0) gapPx.value = rem * 2
}

onMounted(() => {
  if (typeof window.matchMedia === 'function') {
    printQuery = window.matchMedia('print')
    printing.value = printQuery.matches
    printQuery.addEventListener('change', onPrintChange)
  }
  window.addEventListener('beforeprint', onBeforePrint)
  window.addEventListener('afterprint', onAfterPrint)
  measure()
  if (typeof ResizeObserver === 'undefined') return
  // The probe resizes with the font size; the body with the viewport. Measure
  // on the next frame so a column change does not re-trigger the observer
  // inside the same frame.
  resizeObserver = new ResizeObserver(() => {
    if (measureFrame !== null) return
    measureFrame = requestAnimationFrame(() => {
      measureFrame = null
      measure()
    })
  })
  if (songBody.value) resizeObserver.observe(songBody.value)
  if (charProbe.value) resizeObserver.observe(charProbe.value)
})

interface ChordSpan {
  type: 'chord'
  chord: string
  position: number
}
interface TextSpan {
  type: 'text'
  text: string
  position: number
}
type Span = ChordSpan | TextSpan

interface RenderedLine {
  spans: Span[]
}
interface RenderedSection {
  label: string | null
  title: string | null
  lines: RenderedLine[]
}

function parseChordPro(text: string, semitones: number) {
  const lines = text.split('\n')
  const sections: RenderedSection[] = []
  let currentSection: RenderedSection = { label: null, title: null, lines: [] }
  // Title, artist, capo and key come from the song's fields only (#37).
  const meta = {
    title: props.title,
    artist: props.artist,
    capo: props.capo ?? 0,
    key: props.songKey ?? (null as string | null),
    startingNote: null as string | null,
    rhythm: null as string | null,
  }

  for (const raw of lines) {
    const stripped = raw.trim()
    if (stripped.startsWith('{') && stripped.endsWith('}')) {
      const content = stripped.slice(1, -1)
      const colon = content.indexOf(':')
      const tag = colon >= 0 ? content.slice(0, colon).trim() : content
      const val = colon >= 0 ? content.slice(colon + 1).trim() : ''
      if (tag === 'starting_note') {
        if (val) meta.startingNote = val
      } else if (tag === 'rhythm') {
        if (val) meta.rhythm = val
      } else if (tag.startsWith('start_of_')) {
        if (currentSection.lines.length > 0) sections.push(currentSection)
        currentSection = { label: tag.slice(9), title: val || null, lines: [] }
      } else if (tag.startsWith('end_of_')) {
        if (currentSection.lines.length > 0) sections.push(currentSection)
        currentSection = { label: null, title: null, lines: [] }
      }
      continue
    }
    if (stripped === '') {
      if (currentSection.lines.length > 0) {
        sections.push(currentSection)
        currentSection = { label: null, title: null, lines: [] }
      }
      continue
    }
    const spans: Span[] = []
    const re = /\[([^\]]+)\]/g
    let lastIdx = 0
    let lyricPos = 0
    let m: RegExpExecArray | null
    while ((m = re.exec(raw)) !== null) {
      if (m.index > lastIdx) {
        const text = raw.slice(lastIdx, m.index)
        spans.push({ type: 'text', text, position: lyricPos })
        lyricPos += text.length
      }
      spans.push({
        type: 'chord',
        chord: transposeChord(m[1], semitones),
        position: lyricPos,
      })
      lastIdx = re.lastIndex
    }
    if (lastIdx < raw.length) {
      spans.push({ type: 'text', text: raw.slice(lastIdx), position: lyricPos })
    }
    if (spans.length > 0) currentSection.lines.push({ spans })
  }
  if (currentSection.lines.length > 0) sections.push(currentSection)
  return { sections, ...meta }
}

const parsed = computed(() =>
  parseChordPro(props.chordpro, transpose.value + (props.shapeShift ?? 0)),
)

// First flat line index of each section, for activeLine / line-select.
const sectionOffsets = computed(() => {
  const offsets: number[] = []
  let total = 0
  for (const section of parsed.value.sections) {
    offsets.push(total)
    total += section.lines.length
  }
  return offsets
})

function lineIndex(sectionIndex: number, lineIndexInSection: number): number {
  return sectionOffsets.value[sectionIndex] + lineIndexInSection
}

function lineClasses(base: string, si: number, li: number) {
  return [base, { 'active-line': props.activeLine === lineIndex(si, li) }]
}

function chordRow(spans: Span[]): string {
  const chars: string[] = []
  for (const span of spans) {
    if (span.type === 'chord') {
      while (chars.length < span.position) chars.push('\xa0')
      for (let i = 0; i < span.chord.length; i++) chars.push(span.chord[i])
    }
  }
  return chars.join('') || '\xa0'
}

function lyricRow(spans: Span[]): string {
  return spans.map((s) => (s.type === 'text' ? s.text : '')).join('')
}

interface RenderedChord {
  chord: string
  /** Rendered column after earlier chords at the same lyric position. */
  column: number
}

function chordColumns(spans: Span[]): RenderedChord[] {
  let cursor = 0
  const rendered: RenderedChord[] = []
  for (const span of spans) {
    if (span.type !== 'chord') continue
    cursor = Math.max(cursor, span.position)
    rendered.push({ chord: span.chord, column: cursor })
    cursor += span.chord.length
  }
  return rendered
}

function lineLength(spans: Span[]): number {
  if (displayMode.value === 'inline') {
    return spans.reduce((n, s) => n + (s.type === 'chord' ? s.chord.length + 2 : s.text.length), 0)
  }
  const chords = chordColumns(spans)
  const last = chords[chords.length - 1]
  return Math.max(lyricRow(spans).length, last ? last.column + last.chord.length : 0)
}

const longestLine = computed(() => {
  let longest = 0
  for (const section of parsed.value.sections) {
    for (const line of section.lines) longest = Math.max(longest, lineLength(line.spans))
  }
  return longest
})

const twoColumnsFitNow = computed(() =>
  twoColumnsFit(bodyWidth.value, gapPx.value, charWidth.value, longestLine.value),
)
const screenDoubleColumn = computed(() => requestedLayout.value !== '1' && twoColumnsFitNow.value)
/** 2 columns were asked for but cannot fit: say why instead of overlapping. */
const columnsFallback = computed(
  () => requestedLayout.value === '2' && bodyWidth.value > 0 && !twoColumnsFitNow.value,
)

/** Characters that fit on one rendered line; Infinity before measuring. */
const maxLineChars = computed(() => {
  if (printing.value || bodyWidth.value <= 0 || charWidth.value <= 0) return Infinity
  const width = screenDoubleColumn.value ? (bodyWidth.value - gapPx.value) / 2 : bodyWidth.value
  return Math.max(1, Math.floor(width / charWidth.value))
})

interface AboveSegment {
  chordText: string
  lyricText: string
  chords: RenderedChord[]
}

/**
 * Split a chords-above line that is wider than the column. The chord row and
 * the lyric row break at the same column, between words and never inside a
 * chord, so every chord stays above its syllable (#197).
 */
function aboveSegments(spans: Span[], maxChars: number): AboveSegment[] {
  const chords = chordColumns(spans)
  const chordText = chordRow(spans)
  const lyricText = lyricRow(spans)
  const total = Math.max(chordText.length, lyricText.length)
  if (total <= maxChars) return [{ chordText, lyricText, chords }]

  const covered = new Array<boolean>(total).fill(false)
  const starts = new Set<number>()
  for (const c of chords) {
    starts.add(c.column)
    for (let i = c.column; i < c.column + c.chord.length; i++) covered[i] = true
  }
  const insideChord = (i: number) => covered[i] && !starts.has(i)
  const blankAt = (i: number) => (lyricText[i] ?? ' ') === ' ' && !covered[i]
  const wordBoundary = (i: number) =>
    i >= lyricText.length || lyricText[i] === ' ' || lyricText[i - 1] === ' '

  const segments: AboveSegment[] = []
  let start = 0
  while (start < total) {
    if (segments.length > 0) {
      while (start < total && blankAt(start)) start++
      if (start >= total) break
    }
    let end = Math.min(total, start + maxChars)
    if (end < total) {
      let cut = end
      while (cut > start && (insideChord(cut) || !wordBoundary(cut))) cut--
      if (cut > start) {
        end = cut
      } else {
        // One very long word: cut it, but still not through a chord.
        cut = end
        while (cut > start && insideChord(cut)) cut--
        if (cut > start) end = cut
      }
    }
    const chordSlice = chordText.slice(start, end)
    segments.push({
      chordText: chordSlice.trim() ? chordSlice : '\xa0',
      lyricText: lyricText.slice(start, end),
      chords: chords
        .filter((c) => c.column >= start && c.column < end)
        .map((c) => ({ chord: c.chord, column: c.column - start })),
    })
    start = end
  }
  return segments
}

const chordVariants = computed(() => {
  const chord = activeChord.value
  if (!chord) return []
  const match = chord.match(/^([A-G][#b]?)/)
  if (!match) return [chord]
  const root = match[1]
  const bass = root === 'G' ? 'C' : 'G'
  return [
    ...new Set([
      chord,
      root,
      `${root}m`,
      `${root}7`,
      `${root}maj7`,
      `${root}m7`,
      `${root}sus4`,
      `${root}/${bass}`,
    ]),
  ]
})

async function loadChordShape(chord: string) {
  const request = ++chordRequest
  activeFrets.value = undefined
  chordError.value = ''
  chordLoading.value = true
  try {
    const shape = await getChordShape(chord)
    if (request === chordRequest && activeChord.value === chord) {
      activeFrets.value = shape.frets
    }
  } catch {
    if (request === chordRequest && activeChord.value === chord) {
      chordError.value = 'Showing a local shape'
    }
  } finally {
    if (request === chordRequest) chordLoading.value = false
  }
}

function closeChord(restoreFocus = true) {
  activeChord.value = null
  activeFrets.value = undefined
  chordLoading.value = false
  chordError.value = ''
  chordRequest += 1
  document.removeEventListener('pointerdown', onChordPointerDown)
  document.removeEventListener('keydown', onChordKeydown, true)
  const trigger = chordTrigger.value
  chordTrigger.value = null
  if (restoreFocus) trigger?.focus()
}

function onChordPointerDown(event: PointerEvent) {
  const target = event.target as Element
  if (chordPopover.value?.contains(target) || chordTrigger.value?.contains(target)) return
  // Another chord replaces the current popover; let its click handler do it.
  if (target.closest?.('.chord-btn')) return
  closeChord()
}

function onChordKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    // Capture phase: close the reference before performance mode exits.
    event.stopPropagation()
    closeChord()
  }
}

function openChord(chord: string, line: number, event: MouseEvent) {
  const trigger = event.currentTarget
  if (!(trigger instanceof HTMLElement)) return
  emit('line-select', line)
  if (activeChord.value === chord && chordPopover.value) {
    closeChord()
    return
  }
  activeChord.value = chord
  chordTrigger.value = trigger
  const width = Math.min(300, window.innerWidth - 16)
  const rect = trigger.getBoundingClientRect()
  popoverStyle.value = {
    top: `${Math.max(8, Math.min(rect.bottom + 6, window.innerHeight - 330))}px`,
    left: `${Math.max(8, Math.min(rect.left, window.innerWidth - width - 8))}px`,
  }
  document.removeEventListener('pointerdown', onChordPointerDown)
  document.addEventListener('pointerdown', onChordPointerDown)
  document.removeEventListener('keydown', onChordKeydown, true)
  document.addEventListener('keydown', onChordKeydown, true)
  void loadChordShape(chord)
  void nextTick(() => chordPopover.value?.focus())
}

function chooseVariant(chord: string) {
  activeChord.value = chord
  void loadChordShape(chord)
}

onBeforeUnmount(() => {
  resizeObserver?.disconnect()
  printQuery?.removeEventListener('change', onPrintChange)
  window.removeEventListener('beforeprint', onBeforePrint)
  window.removeEventListener('afterprint', onAfterPrint)
  if (measureFrame !== null) cancelAnimationFrame(measureFrame)
  document.removeEventListener('pointerdown', onChordPointerDown)
  document.removeEventListener('keydown', onChordKeydown, true)
})
</script>

<template>
  <div ref="songDisplay" class="song-display">
    <div v-if="!hideControls" class="song-controls">
      <div v-if="!hideSettingsControls" class="transpose-control">
        <button
          @click="settingsStore.setTranspose(Math.max(-11, transpose - 1))"
          class="ctrl-btn"
          title="Transpose down"
        >
          &minus;
        </button>
        <span class="ctrl-label">Transpose: {{ transpose > 0 ? '+' : '' }}{{ transpose }}</span>
        <button
          @click="settingsStore.setTranspose(Math.min(11, transpose + 1))"
          class="ctrl-btn"
          title="Transpose up"
        >
          +
        </button>
        <button
          v-if="transpose !== 0"
          @click="settingsStore.setTranspose(0)"
          class="ctrl-btn ctrl-reset"
          title="Reset"
        >
          Reset
        </button>
      </div>
      <div v-if="!hideSettingsControls" class="mode-toggle">
        <button
          :class="['ctrl-btn', { active: displayMode === 'above' }]"
          @click="settingsStore.setDisplayMode('above')"
          title="Chords above lyrics"
        >
          Above
        </button>
        <button
          :class="['ctrl-btn', { active: displayMode === 'inline' }]"
          @click="settingsStore.setDisplayMode('inline')"
          title="Chords inline with text"
        >
          Inline
        </button>
      </div>
      <div
        v-if="!hideSettingsControls && columnsOverride === undefined"
        class="column-toggle"
        role="group"
        aria-label="Columns"
      >
        <button
          v-for="option in layoutOptions"
          :key="option.value"
          type="button"
          :class="['ctrl-btn', { active: columnLayout === option.value }]"
          :aria-pressed="columnLayout === option.value"
          :title="option.title"
          @click="setColumnLayout(option.value)"
        >
          {{ option.label }}
        </button>
      </div>
      <div class="autoscroll-controls">
        <button
          :class="['ctrl-btn', { active: autoScroll }]"
          @click="toggleAutoScroll"
          title="Auto-scroll"
        >
          {{ autoScroll ? 'Stop' : 'Scroll' }}
        </button>
        <button
          v-if="autoScroll"
          @click="setSpeed(-0.1)"
          class="ctrl-btn ctrl-sm"
          title="Slower"
          aria-label="Slower"
        >
          −
        </button>
        <span v-if="autoScroll" class="ctrl-label">{{ scrollSpeed.toFixed(1) }}</span>
        <button
          v-if="autoScroll"
          @click="setSpeed(0.1)"
          class="ctrl-btn ctrl-sm"
          title="Faster"
          aria-label="Faster"
        >
          +
        </button>
      </div>
    </div>

    <div class="song-header">
      <h1 class="song-title">{{ parsed.title }}</h1>
      <h2 class="song-artist">{{ parsed.artist }}</h2>
      <div
        v-if="parsed.capo || parsed.key || parsed.startingNote || parsed.rhythm || suggestedKey"
        class="song-meta"
      >
        <span v-if="parsed.capo">Capo: {{ parsed.capo }}</span>
        <span v-if="parsed.key">Key: {{ transposeChord(parsed.key, transpose) }}</span>
        <span v-if="parsed.startingNote"
          >Starting note: {{ transposeChord(parsed.startingNote, transpose) }}</span
        >
        <span v-if="parsed.rhythm">Rhythm: {{ parsed.rhythm }}</span>
        <span v-if="suggestedKey && suggestedKey !== parsed.key" class="suggested-key"
          >Suggested: {{ suggestedKey }}</span
        >
      </div>
    </div>

    <p v-if="columnsFallback" class="columns-note" role="status">
      Two columns do not fit this screen at this text size, so the song is shown in one column.
    </p>

    <div
      ref="songBody"
      class="song-body"
      :class="[
        'mode-' + displayMode,
        { 'double-column': printDoubleColumn, 'screen-double-column': screenDoubleColumn },
      ]"
    >
      <span ref="charProbe" class="char-probe" aria-hidden="true">0000000000</span>
      <div
        v-for="(section, si) in parsed.sections"
        :key="si"
        :class="['section', { long: section.lines.length > 10 }]"
      >
        <div v-if="section.label" class="section-label">
          {{ section.title || section.label.charAt(0).toUpperCase() + section.label.slice(1) }}
        </div>
        <template v-for="(line, li) in section.lines" :key="li">
          <div
            v-if="displayMode === 'above'"
            :class="lineClasses('line-above', si, li)"
            :data-line="lineIndex(si, li)"
            @click="emit('line-select', lineIndex(si, li))"
          >
            <template v-for="(segment, gi) in aboveSegments(line.spans, maxLineChars)" :key="gi">
              <div class="chord-row">
                <span class="chord-text" aria-hidden="true">{{ segment.chordText }}</span>
                <button
                  v-for="(chord, ci) in segment.chords"
                  :key="`${chord.chord}-${chord.column}-${ci}`"
                  type="button"
                  class="chord-btn chord-above-btn"
                  :style="{ left: `${chord.column}ch`, width: `${chord.chord.length}ch` }"
                  :aria-label="chord.chord"
                  aria-haspopup="dialog"
                  :aria-expanded="activeChord === chord.chord"
                  @click.stop="openChord(chord.chord, lineIndex(si, li), $event)"
                />
              </div>
              <div class="lyric-row">
                <span>{{ segment.lyricText }}</span>
              </div>
            </template>
          </div>
          <div
            v-else
            :class="lineClasses('line-inline', si, li)"
            :data-line="lineIndex(si, li)"
            @click="emit('line-select', lineIndex(si, li))"
          >
            <template v-for="(span, pi) in line.spans" :key="pi">
              <button
                v-if="span.type === 'chord'"
                type="button"
                class="chord-btn chord-inline"
                :aria-label="span.chord"
                aria-haspopup="dialog"
                :aria-expanded="activeChord === span.chord"
                @click.stop="openChord(span.chord, lineIndex(si, li), $event)"
              >
                [{{ span.chord }}]
              </button>
              <span v-else>{{ span.text }}</span>
            </template>
          </div>
        </template>
      </div>
    </div>

    <div
      v-if="activeChord"
      ref="chordPopover"
      class="chord-popover"
      role="dialog"
      aria-label="Chord reference"
      tabindex="-1"
      :style="popoverStyle"
    >
      <div class="chord-popover-header">
        <strong>{{ activeChord }}</strong>
        <button
          type="button"
          class="chord-popover-close"
          aria-label="Close chord reference"
          @click="closeChord()"
        >
          ×
        </button>
      </div>
      <ChordDiagram :chord="activeChord" :frets="activeFrets" />
      <div class="chord-variants">
        <button
          v-for="variant in chordVariants"
          :key="variant"
          type="button"
          :class="['chord-variant', { active: variant === activeChord }]"
          @click="chooseVariant(variant)"
        >
          {{ variant }}
        </button>
      </div>
      <p v-if="chordLoading" class="chord-note">Loading shape...</p>
      <p v-else-if="chordError" class="chord-note">{{ chordError }}</p>
    </div>
  </div>
</template>

<style scoped>
.song-display {
  padding-bottom: 2rem;
}

.song-controls {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 0.5rem;
  margin-bottom: 1rem;
  padding-bottom: 0.75rem;
  border-bottom: 1px solid var(--border);
}
.transpose-control,
.mode-toggle,
.column-toggle {
  display: flex;
  align-items: center;
  gap: 0.35rem;
}
.ctrl-btn {
  background: var(--surface);
  border: 1px solid var(--border);
  color: var(--text);
  padding: 0.3rem 0.65rem;
  border-radius: 4px;
  cursor: pointer;
  font-size: 0.85rem;
  font-family: inherit;
}
.ctrl-btn:hover {
  border-color: var(--accent);
}
.ctrl-btn.active {
  background: var(--accent);
  color: #000;
  border-color: var(--accent);
}
.ctrl-label {
  font-size: 0.85rem;
  color: var(--text-muted);
  min-width: 90px;
  text-align: center;
}
.ctrl-reset {
  font-size: 0.75rem;
  color: var(--text-muted);
}
.ctrl-sm {
  font-size: 0.75rem;
  padding: 0.2rem 0.4rem;
}
.autoscroll-controls {
  display: flex;
  align-items: center;
  gap: 0.25rem;
}

.song-header {
  margin-bottom: 1.25rem;
}
.song-title {
  font-size: 1.5rem;
  margin: 0;
}
.song-artist {
  font-size: 1.1rem;
  color: var(--text-muted);
  margin: 0.25rem 0;
  font-weight: normal;
}
.song-meta {
  font-size: 0.85rem;
  color: var(--text-muted);
  display: flex;
  gap: 1rem;
  flex-wrap: wrap;
}
.suggested-key {
  color: var(--accent);
  font-style: italic;
}

.section {
  margin-bottom: 1rem;
}
.section-label {
  font-weight: 700;
  color: var(--accent);
  font-size: 0.85rem;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  margin-bottom: 0.35rem;
}

/* Above mode */
.mode-above {
  font-family: 'Courier New', 'Consolas', 'Liberation Mono', monospace;
  font-size: var(--song-font-size, 1rem);
}
/* Screen columns (#197): only when two columns fit; see screenDoubleColumn. */
.song-body {
  position: relative;
  min-width: 0;
}
.char-probe {
  position: absolute;
  visibility: hidden;
  pointer-events: none;
  white-space: pre;
  top: 0;
  left: 0;
}
.columns-note {
  font-size: 0.85rem;
  color: var(--text-muted);
  margin: 0 0 0.75rem;
}
@media screen {
  .screen-double-column {
    column-count: 2;
    column-gap: 2rem;
  }
  .screen-double-column .section {
    break-inside: avoid;
  }
  .screen-double-column .section.long {
    break-inside: auto;
  }
  .screen-double-column .section-label {
    break-after: avoid;
  }
  .screen-double-column .line-above,
  .screen-double-column .line-inline {
    break-inside: avoid;
  }
}
.line-above {
  margin-bottom: 0.15rem;
}
.chord-row {
  position: relative;
  white-space: pre;
  overflow: visible;
  min-height: 1.2em;
}
.chord-text {
  font-weight: 700;
  color: var(--accent);
}
.lyric-row {
  white-space: pre;
  overflow: visible;
  color: var(--text);
  margin-top: -0.05rem;
}

/* Clickable chords and their reference popover (#142). */
.chord-btn {
  font: inherit;
  color: inherit;
  background: none;
  border: 0;
  padding: 0;
  cursor: pointer;
}
.chord-above-btn {
  position: absolute;
  top: 50%;
  height: 1.5rem;
  min-width: 1.5rem;
  transform: translateY(-50%);
  border-radius: 3px;
  touch-action: manipulation;
}
.chord-above-btn:hover,
.chord-above-btn:focus-visible {
  background: color-mix(in srgb, var(--accent) 22%, transparent);
  outline: 1px solid var(--accent);
}
.chord-inline:hover,
.chord-inline:focus-visible {
  background: color-mix(in srgb, var(--accent) 22%, transparent);
  outline: none;
  text-decoration: underline;
}
.chord-popover {
  position: fixed;
  z-index: 1200;
  width: min(300px, calc(100vw - 16px));
  max-height: calc(100vh - 16px);
  overflow-y: auto;
  padding: 0.75rem;
  background: var(--surface);
  border: 1px solid var(--accent);
  border-radius: 6px;
  box-shadow: 0 8px 24px rgb(0 0 0 / 35%);
}
.chord-popover:focus {
  outline: none;
}
.chord-popover-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  margin-bottom: 0.5rem;
}
.chord-popover-header strong {
  color: var(--accent);
  font-size: 1.05rem;
}
.chord-popover-close {
  background: none;
  border: 0;
  color: var(--text-muted);
  font-size: 1.2rem;
  line-height: 1;
  cursor: pointer;
}
.chord-variants {
  display: flex;
  flex-wrap: wrap;
  gap: 0.3rem;
  margin-top: 0.5rem;
}
.chord-variant {
  padding: 0.2rem 0.45rem;
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: 3px;
  color: var(--text-muted);
  font-size: 0.78rem;
  cursor: pointer;
}
.chord-variant.active {
  background: var(--accent);
  border-color: var(--accent);
  color: #000;
}
.chord-note {
  margin: 0.4rem 0 0;
  color: var(--text-muted);
  font-size: 0.75rem;
}

/* Inline mode */
.mode-inline {
  font-family: 'Courier New', 'Consolas', 'Liberation Mono', monospace;
  font-size: var(--song-font-size, 1rem);
  line-height: 1.6;
}
.active-line {
  background: color-mix(in srgb, var(--accent) 22%, transparent);
  border-radius: 3px;
  box-shadow: -0.4rem 0 0 var(--accent);
}
.line-inline {
  white-space: pre-wrap;
  word-break: break-word;
}
.chord-inline {
  font-weight: 700;
  color: var(--accent);
}

@media print {
  .song-display {
    padding-bottom: 0 !important;
  }
  .song-controls {
    display: none !important;
  }
  .columns-note {
    display: none !important;
  }
  .chord-popover {
    display: none !important;
  }
  .mode-above {
    font-size: 9pt !important;
  }
  .mode-inline {
    font-size: 9pt !important;
  }
  .chord-text,
  .chord-inline,
  .chord-btn {
    color: #2c5282 !important;
  }
  .song-title {
    font-size: 14pt !important;
  }
  .song-artist {
    font-size: 11pt !important;
  }
  .section-label {
    font-size: 10pt !important;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    border-bottom: 1px solid #e0d0b0;
    padding-bottom: 1pt;
    margin: 8pt 0 3pt 0;
  }
  .double-column.mode-above,
  .double-column.mode-inline {
    column-count: 2;
    column-gap: 10mm;
  }
  .section-label {
    break-after: avoid;
  }
  .section {
    break-inside: avoid;
  }
  .section.long {
    break-inside: auto;
  }
  .line-above,
  .line-inline {
    break-inside: avoid;
  }
  .song-title,
  .song-artist,
  .song-meta,
  .lyric-row {
    color: #000 !important;
  }
  .chord-row,
  .lyric-row {
    white-space: pre-wrap !important;
    overflow-wrap: anywhere;
    max-width: 100%;
  }
}
</style>
