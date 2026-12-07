import * as alphaTab from '@coderline/alphatab'
import { describe, expect, it } from 'vitest'

import {
  EmptyGuitarProDraftError,
  UnreadableGuitarProError,
  draftNotice,
  readGuitarProDraft,
} from './guitarProDraft'
import lyricsChordsStudy from '../../e2e/fixtures/lyrics-chords-study.gp?inline'
import openStringStudy from '../../e2e/fixtures/open-string-study.gp?inline'
import notATab from '../../e2e/fixtures/not-a-tab.txt?raw'
import lyricsChordsGolden from './testdata/lyrics-chords-study.cho?raw'

function bytesFromDataUrl(dataUrl: string): Uint8Array {
  const binary = atob(dataUrl.slice(dataUrl.indexOf(',') + 1))
  return Uint8Array.from(binary, (char) => char.charCodeAt(0))
}

// Builds a real GP7 file from alphaTex, so each case goes through the same
// file reader as an uploaded tab.
function gpFromTex(tex: string): Uint8Array {
  const settings = new alphaTab.Settings()
  const importer = new alphaTab.importer.AlphaTexImporter()
  importer.initFromString(tex, settings)
  return new alphaTab.exporter.Gp7Exporter().export(importer.readScore(), settings)
}

describe('readGuitarProDraft', () => {
  it('aligns lyrics and chords from separate tracks (golden file)', () => {
    const draft = readGuitarProDraft(bytesFromDataUrl(lyricsChordsStudy))

    expect(draft).toMatchObject({
      title: 'Lyrics and Chords Study',
      artist: 'Songbook',
      key: 'G',
      hasLyrics: true,
      hasChords: true,
    })
    expect(draft.body + '\n').toBe(lyricsChordsGolden)
    expect(draftNotice(draft)).toBeNull()
  })

  it('guesses chords from the notes of a file without chord names (fixture)', () => {
    const draft = readGuitarProDraft(bytesFromDataUrl(openStringStudy))

    // The second bar holds G, B, D and G#, which fit no chord well.
    expect(draft.body).toBe('{tempo: 100}\n\n[Em] [G?]')
    expect(draft).toMatchObject({ hasChords: true, inferredChords: true, uncertainChords: 1 })
    expect(draftNotice(draft)).toBe(
      'The chords were guessed from the notes; check them in the editor. ' +
        '1 uncertain chord is marked with ?. ' +
        'This file has no lyrics; add them in the editor. Looking up lyrics is planned (#259).',
    )
  })

  it('refuses a file without lyrics, chord names or notes and names the follow-up work', () => {
    const read = () => readGuitarProDraft(gpFromTex('\\track "Guitar"\n:1 r | r |'))

    expect(read).toThrow(EmptyGuitarProDraftError)
    expect(read).toThrow(/no lyrics, chord names or notes.*#259/)
  })

  it('refuses a file that is not a Guitar Pro tab', () => {
    expect(() => readGuitarProDraft(new TextEncoder().encode(notATab))).toThrow(
      UnreadableGuitarProError,
    )
  })

  it('reads chords from the lyric track and wraps lines without splitting a word', () => {
    const draft = readGuitarProDraft(
      gpFromTex(`
\\title "Wrap"
\\track "Voice"
\\lyrics "one two three six-teen five"
\\ks aminor
\\chord ("Am" 0 1 2 2 0 x)
\\chord ("E" 0 0 1 2 2 0)
:1 3.3{ch "Am"} | 3.3 | 3.3{ch "E"} | 3.3 | 3.3 | 3.3 | 3.3{ch "Am"} |
`),
    )

    expect(draft.key).toBe('Am')
    expect(draft.body).toBe('{tempo: 120}\n\n[Am]one two [E]three sixteen\nfive [Am]')
  })

  it('makes a draft from lyrics alone and says chords are missing', () => {
    const draft = readGuitarProDraft(
      gpFromTex(`
\\title "Words"
\\track "Voice"
\\lyrics "la la"
\\section "Refrain" :2 3.3 3.3 |
`),
    )

    expect(draft.body).toBe('{tempo: 120}\n\n{start_of_chorus: Refrain}\nla la\n{end_of_chorus}')
    expect(draft.hasChords).toBe(false)
    expect(draftNotice(draft)).toMatch(/lyrics but no chord names or accompaniment/)
  })

  it('makes a draft from chords alone and says lyrics are missing', () => {
    const draft = readGuitarProDraft(
      gpFromTex(`
\\track "Guitar"
\\chord ("D" 2 3 2 0 x x)
\\chord ("A" 0 2 2 2 0 x)
\\section "Bridge" :2 0.4{ch "D"} 0.5{ch "A"} |
`),
    )

    expect(draft.body).toBe('{tempo: 120}\n\n{start_of_bridge: Bridge}\n[D] [A]\n{end_of_bridge}')
    expect(draftNotice(draft)).toMatch(/^This file has no lyrics.*#259/)
    expect(draft.inferredChords).toBe(false)
  })

  it('removes spaces and brackets from chord names', () => {
    const draft = readGuitarProDraft(
      gpFromTex(`
\\track "Guitar"
\\chord ("C maj7" 0 0 0 2 3 x)
\\chord ("[G]" 3 0 0 0 2 3)
:2 0.4{ch "C maj7"} 0.5{ch "[G]"} |
`),
    )

    expect(draft.body).toBe('{tempo: 120}\n\n[Cmaj7] [G]')
  })

  it('leaves out a section that holds only rests', () => {
    const draft = readGuitarProDraft(
      gpFromTex(`
\\track "Voice"
\\lyrics "la la"
\\section "Intro" :2 r r | \\section "Verse" 3.3 3.3 |
`),
    )

    expect(draft.body).toBe('{tempo: 120}\n\n{start_of_verse: Verse}\nla la\n{end_of_verse}')
  })

  it('keeps ChordPro markup in the file from becoming chords or directives', () => {
    const draft = readGuitarProDraft(
      gpFromTex(`
\\title "Bad {title: x}"
\\track "Voice"
\\lyrics "x]y {soc}"
\\section "{eoc}" :2 3.3 3.3 |
`),
    )

    expect(draft.title).toBe('Bad {title: x}')
    expect(draft.body).toBe('{tempo: 120}\n\n{start_of_verse: eoc}\nx y soc\n{end_of_verse}')
  })
})

// Open-position voicings in standard tuning, as alphaTex fret.string notes.
const VOICINGS: Record<string, string> = {
  C: '3.5 2.4 0.3 1.2 0.1',
  G: '3.6 2.5 0.4 0.3 0.2 3.1',
  Am: '0.5 2.4 2.3 1.2 0.1',
  Em: '0.6 2.5 2.4 0.3 0.2 0.1',
  D: '0.4 2.3 3.2 2.1',
  F: '1.6 3.5 3.4 2.3 1.2 1.1',
  Dm: '0.4 2.3 3.2 1.1',
  G7: '3.6 2.5 0.4 0.3 0.2 1.1',
  Cmaj7: '3.5 2.4 0.3 0.2 0.1',
  Am7: '0.5 2.4 0.3 1.2 0.1',
  Dm7: '0.4 2.3 1.2 1.1',
  E7: '0.6 2.5 0.4 1.3 0.2 0.1',
  Dsus4: '0.4 2.3 3.2 3.1',
  Dsus2: '0.4 2.3 3.2 0.1',
  Bdim: '2.5 3.4 4.3 3.2',
  A7: '0.5 2.4 0.3 2.2 0.1',
  E: '0.6 2.5 2.4 1.3 0.2 0.1',
  Fmaj7: '3.4 2.3 1.2 0.1',
  Gsus4: '3.6 3.5 0.4 0.3 1.2 3.1',
}
// The root on a bass in standard tuning (g2 d2 a1 e1).
const BASS_ROOTS: Record<string, string> = {
  C: '3.3',
  G: '3.4',
  Am: '0.3',
  Em: '0.4',
  D: '0.2',
  F: '1.4',
  Dm: '0.2',
  G7: '3.4',
  Cmaj7: '3.3',
  Am7: '0.3',
  Dm7: '0.2',
  E7: '0.4',
  Dsus4: '0.2',
  Dsus2: '0.2',
  Bdim: '2.3',
  A7: '0.3',
  E: '0.4',
  Fmaj7: '1.4',
  Gsus4: '3.4',
}
const PROGRESSION = Object.keys(VOICINGS)
const OPEN_STRING_PITCH: Record<number, number> = { 1: 4, 2: 11, 3: 7, 4: 2, 5: 9, 6: 4 }
const C_MAJOR_SCALE = [0, 2, 4, 5, 7, 9, 11]

function strum(chord: string): string {
  return `(${VOICINGS[chord]})`
}

function voicingNotes(chord: string): [number, number][] {
  return VOICINGS[chord].split(' ').map((note) => note.split('.').map(Number) as [number, number])
}

/** The top note of the chord, with the next scale note above it as a passing tone. */
function melodyBar(chord: string): string {
  const [fret, string] = voicingNotes(chord).reduce((top, note) => (note[1] < top[1] ? note : top))
  let passing = fret + 1
  while (!C_MAJOR_SCALE.includes((OPEN_STRING_PITCH[string] + passing) % 12)) passing++
  const top = `${fret}.${string}`
  return `:8 ${top} ${passing}.${string} ${top} ${passing}.${string} :4 ${top} ${top}`
}

function arpeggioBar(chord: string): string {
  const notes = voicingNotes(chord)
  return ':8 ' + Array.from({ length: 8 }, (_, i) => notes[i % notes.length].join('.')).join(' ')
}

function bars(render: (chord: string) => string): string {
  return PROGRESSION.map(render).join(' | ') + ' |'
}

function chordNames(body: string): string[] {
  return [...body.matchAll(/\[([^\]]+)\]/g)].map((match) => match[1])
}

const BASS_TRACK = `\\track "Bass"
\\staff {tabs}
\\tuning g2 d2 a1 e1
${bars((chord) => `:2 ${BASS_ROOTS[chord]} ${BASS_ROOTS[chord]}`)}`

describe('readGuitarProDraft chord guessing', () => {
  it('names at least 85% of bars right from a melody, an arpeggio and a bass', () => {
    const draft = readGuitarProDraft(
      gpFromTex(`
\\track "Lead"
\\staff {tabs}
${bars(melodyBar)}
\\track "Guitar"
\\staff {tabs}
${bars(arpeggioBar)}
${BASS_TRACK}
`),
    )

    // Neighbouring chords differ, so each bar shows exactly one chord.
    const guessed = chordNames(draft.body).map((name) => name.replace(/\?$/, ''))
    expect(guessed).toHaveLength(PROGRESSION.length)
    const right = guessed.filter((name, bar) => name === PROGRESSION[bar]).length
    expect(right / PROGRESSION.length).toBeGreaterThanOrEqual(0.85)
  })

  it('reads strummed chords and ignores the lead and the drums', () => {
    const draft = readGuitarProDraft(
      gpFromTex(`
\\track "Lead"
\\staff {tabs}
${bars(melodyBar)}
\\track "Guitar"
\\staff {tabs}
${bars((chord) => `:8 ${strum(chord)} ${strum(chord)} :4 r ${strum(chord)} :8 ${strum(chord)} ${strum(chord)}`)}
\\track "Drums"
\\instrument percussion
\\articulation defaults
${bars(() => ':4 (42 36 49) 42 (42 38 49) 42')}
${BASS_TRACK}
`),
    )

    expect(chordNames(draft.body)).toEqual(PROGRESSION)
    expect(draft.uncertainChords).toBe(0)
    expect(draftNotice(draft)).toMatch(/^The chords were guessed from the notes; check them/)
  })

  it('prefers a track named for the harmony over other tracks that play chords', () => {
    const draft = readGuitarProDraft(
      gpFromTex(`
\\track "Strings"
:1 ${strum('Am')} |
\\track "Rhythm Guitar"
:1 ${strum('C')} |
`),
    )

    expect(draft.body).toBe('{tempo: 120}\n\n[C]')
  })

  it('ignores a harmony name on a bass or a single-note track', () => {
    const draft = readGuitarProDraft(
      gpFromTex(`
\\track "Acoustic Bass"
\\staff {tabs}
\\tuning g2 d2 a1 e1
:1 ${BASS_ROOTS['Am']} |
\\track "Acoustic Lead"
:4 0.1 1.2 0.1 3.2 |
\\track "Guitar"
:1 ${strum('C')} |
`),
    )

    expect(draft.body).toBe('{tempo: 120}\n\n[C]')
  })

  it('guesses chords from a strummed guitar track that also holds the lyrics', () => {
    const draft = readGuitarProDraft(
      gpFromTex(`
\\track "Guitar"
\\lyrics "Hel-lo there, good-bye now"
:4 ${strum('Em')} ${strum('Em')} r ${strum('Em')} | ${strum('D')} ${strum('D')} r ${strum('D')} |
\\track "Bass"
\\staff {tabs}
\\tuning g2 d2 a1 e1
:1 ${BASS_ROOTS['Em']} | ${BASS_ROOTS['D']} |
`),
    )

    expect(draft.body).toBe('{tempo: 120}\n\n[Em]Hello there, [D]goodbye now')
    expect(draft).toMatchObject({ hasLyrics: true, inferredChords: true, uncertainChords: 0 })
  })

  it('splits a bar that changes chord halfway and writes a held chord once per line', () => {
    const draft = readGuitarProDraft(
      gpFromTex(`
\\track "Guitar"
:4 ${strum('C')} ${strum('C')} ${strum('G')} ${strum('G')} |
:1 ${strum('Am')} | ${strum('Am')} | ${strum('Am')} | ${strum('Am')} |
`),
    )

    expect(draft.body).toBe('{tempo: 120}\n\n[C] [G] [Am]\n[Am]')
  })

  it('places guessed chords over the lyrics and leaves the sung melody out', () => {
    const draft = readGuitarProDraft(
      gpFromTex(`
\\track "Voice"
\\lyrics "Hel-lo there, good-bye now"
:4 5.1 5.1 r 7.1 | 3.2 3.2 r 1.1 |
\\track "Guitar"
:1 ${strum('Em')} | ${strum('D')} |
`),
    )

    expect(draft.body).toBe('{tempo: 120}\n\n[Em]Hello there, [D]goodbye now')
    expect(draft).toMatchObject({ hasLyrics: true, inferredChords: true, uncertainChords: 0 })
    expect(draftNotice(draft)).toBe(
      'The chords were guessed from the notes; check them in the editor.',
    )
  })
})
