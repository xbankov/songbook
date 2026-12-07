import { describe, expect, it } from 'vitest'

import { isScoreFileName, SCORE_ACCEPT, scoreFormatLabel } from './scoreFiles'

describe('score files', () => {
  it('accepts Guitar Pro and MusicXML extensions in any case', () => {
    for (const name of ['riff.gp5', 'song.GP', 'score.musicxml', 'Score.XML', 'score.mxl']) {
      expect(isScoreFileName(name)).toBe(true)
    }
  })

  it('rejects other files', () => {
    for (const name of ['notes.txt', 'musicxml', 'score.xml.zip', '', 'archive.zip']) {
      expect(isScoreFileName(name)).toBe(false)
    }
  })

  it('lists every extension for the file picker', () => {
    expect(SCORE_ACCEPT).toBe('.gp3,.gp4,.gp5,.gpx,.gp,.musicxml,.xml,.mxl')
  })

  it('labels stored formats', () => {
    expect(scoreFormatLabel('musicxml')).toBe('MusicXML')
    expect(scoreFormatLabel('mxl')).toBe('MXL')
    expect(scoreFormatLabel('gp5')).toBe('GP5')
  })
})
