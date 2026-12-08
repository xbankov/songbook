import { describe, expect, it } from 'vitest'

import {
  isScoreFileName,
  isSongFileName,
  SCORE_ACCEPT,
  scoreFormatLabel,
  SONG_FILE_ACCEPT,
} from './scoreFiles'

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

  it('keeps MIDI out of the local player, which cannot read it', () => {
    expect(isScoreFileName('song.mid')).toBe(false)
    expect(isScoreFileName('song.midi')).toBe(false)
  })

  it('accepts scores and MIDI for a song', () => {
    for (const name of ['riff.gp5', 'score.mxl', 'song.mid', 'Song.MIDI']) {
      expect(isSongFileName(name)).toBe(true)
    }
    for (const name of ['notes.txt', 'song.mid.zip', 'mid']) {
      expect(isSongFileName(name)).toBe(false)
    }
    expect(SONG_FILE_ACCEPT).toBe('.gp3,.gp4,.gp5,.gpx,.gp,.musicxml,.xml,.mxl,.mid,.midi')
  })

  it('labels stored formats', () => {
    expect(scoreFormatLabel('musicxml')).toBe('MusicXML')
    expect(scoreFormatLabel('mxl')).toBe('MXL')
    expect(scoreFormatLabel('gp5')).toBe('GP5')
    expect(scoreFormatLabel('midi')).toBe('MIDI')
  })
})
