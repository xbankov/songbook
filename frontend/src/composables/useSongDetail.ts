import { computed, ref, watch } from 'vue'
import {
  analyzeSong,
  listSongSources,
  type SongAnalysis,
  type SongResponse,
  type SongSource,
} from '../api/songs'
import { useSettingsStore } from '../stores/settings'
import { useSongStore } from '../stores/songs'

const CHORD_PATTERN = /^[A-G][#b]?(m|min|maj|dim|aug|sus|add|[0-9])*/i

// The distinct chords written in a ChordPro body, sorted by name.
export function songChords(body: string): string[] {
  const found = new Set<string>()
  for (const match of body.matchAll(/\[([^\]]+)\]/g)) {
    const chord = match[1].trim()
    if (chord && CHORD_PATTERN.test(chord)) found.add(chord)
  }
  return [...found].sort()
}

// Loads the song shown on the song page, with its key analysis and import
// sources, and reloads them whenever the song id changes.
//
// `onLoaded` runs once the song has arrived, so the page can reset its own
// per-song state; it gets null when the song could not be loaded.
export function useSongDetail(songId: () => string, onLoaded: (song: SongResponse | null) => void) {
  const store = useSongStore()
  const settingsStore = useSettingsStore()
  const analysis = ref<SongAnalysis | null>(null)
  const sources = ref<SongSource[]>([])
  const song = computed(() => store.current)
  const chords = computed(() => (song.value ? songChords(song.value.body) : []))
  let loadRequestId = 0

  async function fetchAnalysis(id: string): Promise<SongAnalysis | null> {
    try {
      return await analyzeSong(id)
    } catch (e: unknown) {
      // The key suggestion is optional: the page works without it.
      console.warn('Could not analyse the song key', e)
      return null
    }
  }

  async function fetchSources(id: string): Promise<SongSource[]> {
    try {
      return await listSongSources(id)
    } catch (e: unknown) {
      // Only the "Imported from" line depends on it.
      console.warn('Could not load the song sources', e)
      return []
    }
  }

  async function load(id: string) {
    const request = ++loadRequestId
    // Never show the previous song's key evidence while the next one loads.
    analysis.value = null
    sources.value = []
    // The page still renders with default settings when they fail to load.
    await Promise.all([store.fetchSong(id), settingsStore.fetchSettings().catch(() => {})])
    if (request !== loadRequestId) return
    const loaded = store.current?.id === id ? store.current : null
    onLoaded(loaded)
    // The key analysis and sources come only from the server, which a song
    // read from the device's copy could not reach.
    if (!loaded || store.currentFromDevice) return
    const result = await fetchAnalysis(id)
    if (request !== loadRequestId) return
    analysis.value = result
    const sourceList = await fetchSources(id)
    if (request !== loadRequestId) return
    sources.value = sourceList
  }

  // Analyses the song again after its chords changed, e.g. a restore.
  async function refreshAnalysis() {
    const id = songId()
    const result = await fetchAnalysis(id)
    if (result && songId() === id) analysis.value = result
  }

  watch(songId, (id) => void load(id), { immediate: true })

  return { song, analysis, sources, chords, refreshAnalysis }
}
