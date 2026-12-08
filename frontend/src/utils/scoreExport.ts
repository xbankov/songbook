import * as alphaTab from '@coderline/alphatab'

/**
 * Formats the player can write with alphaTab's own exporters. alphaTab has
 * no MusicXML writer, so MusicXML export is not offered here.
 */
export type ScoreExportFormat = 'midi' | 'gp7'

export const SCORE_EXPORT_FORMATS: Record<
  ScoreExportFormat,
  { label: string; extension: string; mimeType: string }
> = {
  midi: { label: 'MIDI', extension: '.mid', mimeType: 'audio/midi' },
  gp7: {
    label: 'Guitar Pro 7',
    extension: '.gp',
    mimeType: 'application/octet-stream',
  },
}

export class NoTracksToExportError extends Error {
  constructor() {
    super('Choose at least one track to export.')
    this.name = 'NoTracksToExportError'
  }
}

/**
 * Returns a copy of the score that holds only the given tracks, in score
 * order. The copy goes through alphaTab's JSON form so that the loaded
 * score, which the player still renders, is never changed.
 */
export function scoreWithTracks(
  score: alphaTab.model.Score,
  trackIndexes: readonly number[],
  settings: alphaTab.Settings,
): alphaTab.model.Score {
  const keep = new Set(trackIndexes)
  const data = alphaTab.model.JsonConverter.scoreToJsObject(score)
  if (!data) throw new Error('The score could not be copied for export.')
  const tracks = data.get('tracks')
  if (!Array.isArray(tracks)) throw new Error('The score has no track list to export.')
  const kept = tracks.filter((_, index) => keep.has(index))
  if (kept.length === 0) throw new NoTracksToExportError()
  data.set('tracks', kept)
  return alphaTab.model.JsonConverter.jsObjectToScore(data, settings)
}

/**
 * Writes the score in the given format. With `trackIndexes`, only those
 * tracks are written; without it, every track is.
 */
export function exportScore(
  score: alphaTab.model.Score,
  format: ScoreExportFormat,
  trackIndexes?: readonly number[],
): Uint8Array {
  const settings = new alphaTab.Settings()
  const source = trackIndexes ? scoreWithTracks(score, trackIndexes, settings) : score
  if (format === 'gp7') {
    return new alphaTab.exporter.Gp7Exporter().export(source, settings)
  }
  // A multi-track (type 1) file keeps one MIDI track per score track, which
  // MuseScore and DAWs import as separate parts.
  const midiFile = new alphaTab.midi.MidiFile()
  midiFile.format = alphaTab.midi.MidiFileFormat.MultiTrack
  const handler = new alphaTab.midi.AlphaSynthMidiFileHandler(midiFile, true)
  new alphaTab.midi.MidiFileGenerator(source, settings, handler).generate()
  return midiFile.toBinary()
}

/** File name for an export: the source name with the format's extension. */
export function exportFileName(sourceName: string, format: ScoreExportFormat): string {
  const trimmed = sourceName.trim()
  const dot = trimmed.lastIndexOf('.')
  const base = (dot > 0 ? trimmed.slice(0, dot) : trimmed) || 'score'
  return `${base}${SCORE_EXPORT_FORMATS[format].extension}`
}
