import * as alphaTab from '@coderline/alphatab'

type Score = alphaTab.model.Score
type Track = alphaTab.model.Track

// Long enough for a sung phrase, short enough to fit a printed column.
const MAX_BARS_PER_LINE = 4
// Matches the song title and artist columns.
const MAX_FIELD_LENGTH = 512

const MAJOR_KEYS = [
  'Cb',
  'Gb',
  'Db',
  'Ab',
  'Eb',
  'Bb',
  'F',
  'C',
  'G',
  'D',
  'A',
  'E',
  'B',
  'F#',
  'C#',
]
const MINOR_KEYS = [
  'Ab',
  'Eb',
  'Bb',
  'F',
  'C',
  'G',
  'D',
  'A',
  'E',
  'B',
  'F#',
  'C#',
  'G#',
  'D#',
  'A#',
]

export interface GuitarProDraft {
  title: string
  artist: string
  key: string | null
  body: string
  hasLyrics: boolean
  hasChords: boolean
}

/** The file was read, but holds nothing a ChordPro draft can be built from. */
export class EmptyGuitarProDraftError extends Error {
  constructor() {
    super(
      'This file has no lyrics or chord names, so there is nothing to build a draft from. ' +
        'Inferring chords from the notes (#258) and looking up lyrics (#259) are planned.',
    )
    this.name = 'EmptyGuitarProDraftError'
  }
}

/** The file is not a Guitar Pro file alphaTab can read. */
export class UnreadableGuitarProError extends Error {
  readonly cause: unknown

  constructor(cause: unknown) {
    super('This file could not be read as a Guitar Pro tab.')
    this.name = 'UnreadableGuitarProError'
    this.cause = cause
  }
}

interface BarEvent {
  time: number
  chord?: string
  lyric?: string
}

/**
 * Says what the draft lacks, so the user knows which part to add by hand.
 * Returns null when the file had both lyrics and chord names.
 */
export function draftNotice(draft: GuitarProDraft): string | null {
  if (!draft.hasChords) {
    return 'This file has lyrics but no chord names; add chords in the editor. Inferring chords from the notes is planned (#258).'
  }
  if (!draft.hasLyrics) {
    return 'This file has chord names but no lyrics; add lyrics in the editor. Looking up lyrics is planned (#259).'
  }
  return null
}

export function readGuitarProDraft(data: Uint8Array): GuitarProDraft {
  let score: Score
  try {
    score = alphaTab.importer.ScoreLoader.loadScoreFromBytes(data, new alphaTab.Settings())
  } catch (error) {
    // Covers both "no reader knows this format" and a truncated or corrupt
    // file that a reader gave up on.
    if (error instanceof alphaTab.AlphaTabError) {
      throw new UnreadableGuitarProError(error)
    }
    throw error
  }
  return buildGuitarProDraft(score)
}

export function buildGuitarProDraft(score: Score): GuitarProDraft {
  const lyricTrack = score.tracks.find((track) => trackHas(track, beatLyric)) ?? null
  // Chord markers usually sit on the voice or the rhythm guitar. Read them
  // from one track only, so two parts never interleave their chords.
  const chordTrack =
    lyricTrack && trackHas(lyricTrack, beatChord)
      ? lyricTrack
      : (score.tracks.find((track) => trackHas(track, beatChord)) ?? null)
  if (!lyricTrack && !chordTrack) throw new EmptyGuitarProDraftError()

  const body: string[] = []
  if (score.tempo > 0) body.push(`{tempo: ${Math.round(score.tempo)}}`, '')

  let section: string | null = null
  // A section opens on its first line, so a marker over bars with only
  // rests does not leave an empty block for the user to delete.
  let pendingSection: string | null = null
  let line: BarEvent[][] = []
  const flushLine = () => {
    const text = renderLine(line.flat())
    line = []
    if (!text) return
    if (pendingSection) {
      if (body.length > 0 && body[body.length - 1] !== '') body.push('')
      section = sectionLabel(pendingSection)
      body.push(`{start_of_${section}: ${pendingSection}}`)
      pendingSection = null
    }
    body.push(text)
  }
  const closeSection = () => {
    flushLine()
    if (section) body.push(`{end_of_${section}}`, '')
    section = null
    pendingSection = null
  }

  score.masterBars.forEach((masterBar, index) => {
    const sectionName = cleanText(
      masterBar.section?.text || masterBar.section?.marker || '',
      /[{}]/g,
    )
    if (sectionName) {
      closeSection()
      pendingSection = sectionName
    }
    const events = barEvents(index, lyricTrack, chordTrack)
    if (events.length === 0) {
      flushLine()
      return
    }
    if (line.length >= MAX_BARS_PER_LINE && !endsMidWord(line)) flushLine()
    line.push(events)
  })
  closeSection()

  while (body.length > 0 && body[body.length - 1] === '') body.pop()
  return {
    title: cleanText(score.title, /[\r\n]/g).slice(0, MAX_FIELD_LENGTH),
    artist: cleanText(score.artist, /[\r\n]/g).slice(0, MAX_FIELD_LENGTH),
    key: keyName(score),
    body: body.join('\n'),
    hasLyrics: lyricTrack !== null,
    hasChords: chordTrack !== null,
  }
}

function beatLyric(beat: alphaTab.model.Beat): string {
  // ChordPro reads brackets as chords and braces as directives.
  return cleanText(beat.lyrics?.[0] ?? '', /[[\]{}]/g)
}

function beatChord(beat: alphaTab.model.Beat): string {
  // A chord name is one token in ChordPro: a space inside it ("C maj7")
  // would stop it from being read and transposed as a chord.
  return (beat.chord?.name ?? '').replace(/[[\]{}\s]/g, '')
}

function cleanText(text: string, unsafe: RegExp): string {
  return text.replace(unsafe, ' ').replace(/\s+/g, ' ').trim()
}

function barBeats(track: Track, barIndex: number): alphaTab.model.Beat[] {
  return track.staves.flatMap((staff) =>
    (staff.bars[barIndex]?.voices ?? []).flatMap((voice) => voice.beats),
  )
}

function trackHas(track: Track, read: (beat: alphaTab.model.Beat) => string): boolean {
  return track.staves.some((staff) =>
    staff.bars.some((bar) =>
      bar.voices.some((voice) => voice.beats.some((beat) => read(beat) !== '')),
    ),
  )
}

/** Lyrics and chords of one bar, in time order; a chord comes before its syllable. */
function barEvents(
  barIndex: number,
  lyricTrack: Track | null,
  chordTrack: Track | null,
): BarEvent[] {
  const events = new Map<number, BarEvent>()
  const at = (time: number) => {
    let event = events.get(time)
    if (!event) {
      event = { time }
      events.set(time, event)
    }
    return event
  }
  for (const beat of lyricTrack ? barBeats(lyricTrack, barIndex) : []) {
    const lyric = beatLyric(beat)
    if (lyric && at(beat.playbackStart).lyric === undefined) at(beat.playbackStart).lyric = lyric
  }
  for (const beat of chordTrack ? barBeats(chordTrack, barIndex) : []) {
    const chord = beatChord(beat)
    if (chord && at(beat.playbackStart).chord === undefined) at(beat.playbackStart).chord = chord
  }
  return [...events.values()].sort((a, b) => a.time - b.time)
}

function endsMidWord(line: BarEvent[][]): boolean {
  const lyrics = line.flat().filter((event) => event.lyric !== undefined)
  return lyrics.length > 0 && isWordStart(lyrics[lyrics.length - 1].lyric!)
}

// Guitar Pro marks a syllable that continues into the next one with a
// trailing hyphen, e.g. "Sun-" "ny".
function isWordStart(syllable: string): boolean {
  return syllable.length > 1 && syllable.endsWith('-')
}

function renderLine(events: BarEvent[]): string {
  let text = ''
  events.forEach((event, index) => {
    if (event.chord !== undefined) {
      text += `[${event.chord}]`
      // A chord with no syllable before the next chord stands on its own.
      const next = events[index + 1]
      if (event.lyric === undefined && (!next || next.chord !== undefined)) text += ' '
    }
    if (event.lyric !== undefined) {
      text += isWordStart(event.lyric) ? event.lyric.slice(0, -1) : `${event.lyric} `
    }
  })
  return text.trimEnd()
}

function sectionLabel(name: string): 'chorus' | 'bridge' | 'verse' {
  if (/chorus|refrain/i.test(name)) return 'chorus'
  if (/bridge/i.test(name)) return 'bridge'
  return 'verse'
}

function keyName(score: Score): string | null {
  const first = score.masterBars[0]
  if (!first) return null
  const index = first.keySignature + 7
  if (first.keySignatureType === alphaTab.model.KeySignatureType.Minor) {
    return MINOR_KEYS[index] ? `${MINOR_KEYS[index]}m` : null
  }
  return MAJOR_KEYS[index] ?? null
}
