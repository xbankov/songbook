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

  it('refuses a file without lyrics or chord names and names the follow-up work', () => {
    const read = () => readGuitarProDraft(bytesFromDataUrl(openStringStudy))

    expect(read).toThrow(EmptyGuitarProDraftError)
    expect(read).toThrow(/no lyrics or chord names.*#258.*#259/)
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
    expect(draftNotice(draft)).toMatch(/no chord names.*#258/)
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
    expect(draftNotice(draft)).toMatch(/no lyrics.*#259/)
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
