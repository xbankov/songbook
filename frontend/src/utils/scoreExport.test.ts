import * as alphaTab from '@coderline/alphatab'
import { describe, expect, it } from 'vitest'

import { NoTracksToExportError, exportFileName, exportScore, scoreWithTracks } from './scoreExport'
import twoTrackStudy from '../../e2e/fixtures/two-track-study.gp?inline'

function bytesFromDataUrl(dataUrl: string): Uint8Array {
  const binary = atob(dataUrl.slice(dataUrl.indexOf(',') + 1))
  return Uint8Array.from(binary, (char) => char.charCodeAt(0))
}

function loadTwoTrackStudy(): alphaTab.model.Score {
  return alphaTab.importer.ScoreLoader.loadScoreFromBytes(
    bytesFromDataUrl(twoTrackStudy),
    new alphaTab.Settings(),
  )
}

function readMidiTrackCount(bytes: Uint8Array): number {
  const header = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength)
  expect(String.fromCharCode(...bytes.slice(0, 4))).toBe('MThd')
  expect(header.getUint16(8)).toBe(1)
  const trackCount = header.getUint16(10)
  let offset = 14
  for (let i = 0; i < trackCount; i++) {
    expect(String.fromCharCode(...bytes.slice(offset, offset + 4))).toBe('MTrk')
    offset += 8 + header.getUint32(offset + 4)
  }
  expect(offset).toBe(bytes.length)
  return trackCount
}

function noteCount(score: alphaTab.model.Score): number {
  let count = 0
  for (const track of score.tracks) {
    for (const staff of track.staves) {
      for (const bar of staff.bars) {
        for (const voice of bar.voices) {
          for (const beat of voice.beats) count += beat.notes.length
        }
      }
    }
  }
  return count
}

describe('exportScore', () => {
  it('writes a Guitar Pro 7 file that reads back with every track', () => {
    const score = loadTwoTrackStudy()

    const bytes = exportScore(score, 'gp7')
    const reread = alphaTab.importer.ScoreLoader.loadScoreFromBytes(bytes, new alphaTab.Settings())

    expect(reread.title).toBe('Two Track Study')
    expect(reread.tracks.map((track) => track.name)).toEqual(['Guitar', 'Bass'])
    expect(reread.masterBars).toHaveLength(score.masterBars.length)
    expect(noteCount(reread)).toBe(noteCount(score))
  })

  it('writes only the chosen tracks to Guitar Pro 7', () => {
    const score = loadTwoTrackStudy()

    const bytes = exportScore(score, 'gp7', [1])
    const reread = alphaTab.importer.ScoreLoader.loadScoreFromBytes(bytes, new alphaTab.Settings())

    expect(reread.tracks.map((track) => track.name)).toEqual(['Bass'])
    expect(reread.masterBars).toHaveLength(score.masterBars.length)
  })

  it('writes a multi-track MIDI file', () => {
    const score = loadTwoTrackStudy()

    const all = readMidiTrackCount(exportScore(score, 'midi'))
    const bassOnly = readMidiTrackCount(exportScore(score, 'midi', [1]))

    // alphaTab writes one MIDI track per score track; tempo and time
    // signature events go into the first one.
    expect(all).toBe(2)
    expect(bassOnly).toBe(1)
  })

  it('leaves the loaded score unchanged', () => {
    const score = loadTwoTrackStudy()

    exportScore(score, 'gp7', [0])

    expect(score.tracks.map((track) => track.name)).toEqual(['Guitar', 'Bass'])
    expect(score.tracks.map((track) => track.index)).toEqual([0, 1])
  })

  it('refuses an export without tracks', () => {
    const score = loadTwoTrackStudy()

    expect(() => scoreWithTracks(score, [], new alphaTab.Settings())).toThrow(NoTracksToExportError)
    expect(() => exportScore(score, 'midi', [5])).toThrow(NoTracksToExportError)
  })
})

describe('exportFileName', () => {
  it('replaces the extension with the export format', () => {
    expect(exportFileName('Song.gp5', 'gp7')).toBe('Song.gp')
    expect(exportFileName('Song.musicxml', 'midi')).toBe('Song.mid')
    expect(exportFileName('My.Song.v2.gp', 'midi')).toBe('My.Song.v2.mid')
  })

  it('keeps names without an extension and falls back for empty ones', () => {
    expect(exportFileName('Píseň', 'gp7')).toBe('Píseň.gp')
    expect(exportFileName('.gp', 'midi')).toBe('.gp.mid')
    expect(exportFileName('  ', 'midi')).toBe('score.mid')
  })
})
