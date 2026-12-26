import * as alphaTab from '@coderline/alphatab'

import { type ChordGuess, type KeyContext, matchChord } from './chordInference'

type Score = alphaTab.model.Score
type Track = alphaTab.model.Track

// Long enough for a sung phrase, short enough to fit a printed column.
const MAX_BARS_PER_LINE = 4
// Matches the song title and artist columns.
const MAX_FIELD_LENGTH = 512
// Tracks whose name says they carry the harmony, so chords are guessed
// from them before any other track.
const HARMONY_TRACK_NAME = /rhythm|piano|keys|keyboard|organ|chord|acoustic/i
// A bass plays one note at a time even when its name matches, as in the
// General MIDI "Acoustic Bass".
const BASS_TRACK_NAME = /bass/i
// A beat with this many notes is a chord, so its track plays the harmony.
const MIN_CHORD_NOTES = 3
// Shown after a guessed chord the matcher is unsure of.
const UNCERTAIN_MARK = '?'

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
  /** The draft has chords, read from chord names or guessed from the notes. */
  hasChords: boolean
  /** The chords were guessed from the notes, as the file had no chord names. */
  inferredChords: boolean
  /** How many guessed chords are marked as uncertain. */
  uncertainChords: number
}

/** The file was read, but holds nothing a ChordPro draft can be built from. */
export class EmptyGuitarProDraftError extends Error {
  constructor() {
    super(
      'This file has no lyrics, chord names or notes to guess chords from, so there is ' +
        'nothing to build a draft from. Looking up lyrics (#259) is planned.',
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

interface TimedChord {
  time: number
  chord: string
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
  const parts: string[] = []
  if (draft.inferredChords) {
    parts.push('The chords were guessed from the notes; check them in the editor.')
    if (draft.uncertainChords > 0) {
      parts.push(
        `${draft.uncertainChords} uncertain ${draft.uncertainChords === 1 ? 'chord is' : 'chords are'} marked with ${UNCERTAIN_MARK}.`,
      )
    }
  } else if (!draft.hasChords) {
    parts.push(
      'This file has lyrics but no chord names or accompaniment to guess them from; add chords in the editor.',
    )
  }
  if (!draft.hasLyrics) {
    parts.push(
      'This file has no lyrics; add them in the editor. Looking up lyrics is planned (#259).',
    )
  }
  return parts.length > 0 ? parts.join(' ') : null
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
  const hasLyric = (beat: alphaTab.model.Beat) => beatLyric(beat) !== ''
  const hasChord = (beat: alphaTab.model.Beat) => beatChord(beat) !== ''
  const lyricTrack = score.tracks.find((track) => trackHas(track, hasLyric)) ?? null
  // Chord markers usually sit on the voice or the rhythm guitar. Read them
  // from one track only, so two parts never interleave their chords.
  const chordTrack =
    lyricTrack && trackHas(lyricTrack, hasChord)
      ? lyricTrack
      : (score.tracks.find((track) => trackHas(track, hasChord)) ?? null)
  const harmony = chordTrack ? [] : harmonyTracks(score, lyricTrack)
  if (!lyricTrack && !chordTrack && harmony.length === 0) throw new EmptyGuitarProDraftError()
  const key = keyContext(score)

  const body: string[] = []
  if (score.tempo > 0) body.push(`{tempo: ${Math.round(score.tempo)}}`, '')

  let section: string | null = null
  // A section opens on its first line, so a marker over bars with only
  // rests does not leave an empty block for the user to delete.
  let pendingSection: string | null = null
  let line: BarEvent[][] = []
  // A guessed chord is written again only when it changes, but every line
  // starts with its chord.
  let lastGuess: string | null = null
  let uncertainChords = 0
  const flushLine = () => {
    const text = renderLine(line.flat())
    line = []
    lastGuess = null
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
    const marker = masterBar.section
    const sectionName = cleanText(marker?.text || marker?.marker || '', /[{}]/g)
    if (sectionName) {
      closeSection()
      pendingSection = sectionName
    }
    const lyrics = lyricTrack ? barLyrics(lyricTrack, index) : []
    const guesses = harmony.length > 0 ? guessBarChords(harmony, index, masterBar, key) : []
    const named = chordTrack ? barChordNames(chordTrack, index) : []
    if (lyrics.length === 0 && named.length === 0 && guesses.length === 0) {
      flushLine()
      return
    }
    if (line.length >= MAX_BARS_PER_LINE && !endsMidWord(line)) flushLine()
    const chords = [...named]
    for (const { time, guess } of guesses) {
      if (guess.name === lastGuess) continue
      lastGuess = guess.name
      if (guess.uncertain) uncertainChords++
      chords.push({ time, chord: guess.uncertain ? guess.name + UNCERTAIN_MARK : guess.name })
    }
    line.push(barEvents(lyrics, chords))
  })
  closeSection()

  while (body.length > 0 && body[body.length - 1] === '') body.pop()
  return {
    title: cleanText(score.title, /[\r\n]/g).slice(0, MAX_FIELD_LENGTH),
    artist: cleanText(score.artist, /[\r\n]/g).slice(0, MAX_FIELD_LENGTH),
    key: keyName(score),
    body: body.join('\n'),
    hasLyrics: lyricTrack !== null,
    hasChords: chordTrack !== null || harmony.length > 0,
    inferredChords: harmony.length > 0,
    uncertainChords,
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

function trackHas(track: Track, test: (beat: alphaTab.model.Beat) => boolean): boolean {
  return track.staves.some((staff) =>
    staff.bars.some((bar) => bar.voices.some((voice) => voice.beats.some(test))),
  )
}

function soundingNotes(beat: alphaTab.model.Beat): alphaTab.model.Note[] {
  return beat.notes.filter((note) => !note.isDead)
}

/**
 * Tracks to guess chords from: those named for harmony that play chords,
 * else all that play chords, else every pitched track.
 */
function harmonyTracks(score: Score, lyricTrack: Track | null): Track[] {
  const playsChords = (track: Track) =>
    trackHas(track, (beat) => soundingNotes(beat).length >= MIN_CHORD_NOTES)
  // A lyric track that plays one note at a time is the sung melody, which
  // would blur the chords. Many tabs put the lyrics on the rhythm guitar
  // instead, and then that track is the best source of the harmony.
  const pitched = score.tracks.filter(
    (track) =>
      (track !== lyricTrack || playsChords(track)) &&
      !track.isPercussion &&
      trackHas(track, (beat) => soundingNotes(beat).length > 0),
  )
  const chordal = pitched.filter(playsChords)
  // A name alone is not enough: an acoustic lead plays the melody.
  const named = chordal.filter(
    (track) => HARMONY_TRACK_NAME.test(track.name) && !BASS_TRACK_NAME.test(track.name),
  )
  if (named.length > 0) return named
  return chordal.length > 0 ? chordal : pitched
}

function barLyrics(track: Track, barIndex: number): { time: number; lyric: string }[] {
  return barBeats(track, barIndex)
    .map((beat) => ({ time: beat.playbackStart, lyric: beatLyric(beat) }))
    .filter((event) => event.lyric !== '')
}

function barChordNames(track: Track, barIndex: number): TimedChord[] {
  return barBeats(track, barIndex)
    .map((beat) => ({ time: beat.playbackStart, chord: beatChord(beat) }))
    .filter((event) => event.chord !== '')
}

/**
 * One chord for the bar, or one per half when each half clearly holds a
 * different chord. Times are in MIDI ticks from the start of the bar, like a beat's start.
 */
function guessBarChords(
  tracks: Track[],
  barIndex: number,
  masterBar: alphaTab.model.MasterBar,
  key: KeyContext,
): { time: number; guess: ChordGuess }[] {
  const length = masterBar.calculateDuration()
  const whole = guessChord(tracks, barIndex, 0, length, key)
  if (!whole) return []
  const half = length / 2
  const first = guessChord(tracks, barIndex, 0, half, key)
  const second = guessChord(tracks, barIndex, half, length, key)
  // A passing note can turn half a bar into a richer chord (C into Cmaj7).
  // When the whole bar still reads as one of the halves, keep one chord.
  const split =
    first &&
    second &&
    !first.uncertain &&
    !second.uncertain &&
    first.name !== second.name &&
    (whole.uncertain || (whole.name !== first.name && whole.name !== second.name))
  if (split) {
    return [
      { time: 0, guess: first },
      { time: half, guess: second },
    ]
  }
  return [{ time: 0, guess: whole }]
}

/** The chord heard between two times of a bar, weighting each note by how long it sounds. */
function guessChord(
  tracks: Track[],
  barIndex: number,
  from: number,
  to: number,
  key: KeyContext,
): ChordGuess | null {
  const weights = new Array<number>(12).fill(0)
  let lowest: number | null = null
  for (const track of tracks) {
    for (const beat of barBeats(track, barIndex)) {
      const start = Math.max(beat.playbackStart, from)
      const end = Math.min(beat.playbackStart + beat.playbackDuration, to)
      if (end <= start) continue
      for (const note of soundingNotes(beat)) {
        const pitch = note.realValue
        weights[pitch % 12] += end - start
        if (lowest === null || pitch < lowest) lowest = pitch
      }
    }
  }
  return matchChord(weights, lowest === null ? null : lowest % 12, key)
}

/** Lyrics and chords of one bar, in time order; a chord comes before its syllable. */
function barEvents(lyrics: { time: number; lyric: string }[], chords: TimedChord[]): BarEvent[] {
  const events = new Map<number, BarEvent>()
  const at = (time: number) => {
    let event = events.get(time)
    if (!event) {
      event = { time }
      events.set(time, event)
    }
    return event
  }
  for (const { time, lyric } of lyrics) {
    if (at(time).lyric === undefined) at(time).lyric = lyric
  }
  for (const { time, chord } of chords) {
    if (at(time).chord === undefined) at(time).chord = chord
  }
  return [...events.values()].sort((a, b) => a.time - b.time)
}

function endsMidWord(line: BarEvent[][]): boolean {
  const lyrics = line.flat().flatMap(({ lyric }) => (lyric === undefined ? [] : [lyric]))
  return lyrics.length > 0 && isWordStart(lyrics[lyrics.length - 1])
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
      const isLast = index === events.length - 1
      if (event.lyric === undefined && (isLast || events[index + 1].chord !== undefined)) {
        text += ' '
      }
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

// alphaTab stores key signatures per staff; a song has one key, so the first
// staff speaks for all.
function openingKey(score: Score): { sharps: number; minor: boolean } | null {
  if (!score.masterBars.length) return null
  const bar = score.tracks[0].staves[0].bars[0]
  return {
    sharps: bar.keySignature,
    minor: bar.keySignatureType === alphaTab.model.KeySignatureType.Minor,
  }
}

function keyContext(score: Score): KeyContext {
  const { sharps, minor } = openingKey(score) ?? { sharps: 0, minor: false }
  // Each sharp moves the major key up a fifth (7 semitones); each flat, down.
  const major = (((sharps * 7) % 12) + 12) % 12
  return { tonic: minor ? (major + 9) % 12 : major, minor, preferFlats: sharps < 0 }
}

function keyName(score: Score): string | null {
  const key = openingKey(score)
  if (!key) return null
  const index = key.sharps + 7
  if (key.minor) {
    return MINOR_KEYS[index] ? `${MINOR_KEYS[index]}m` : null
  }
  return MAJOR_KEYS[index] ?? null
}
