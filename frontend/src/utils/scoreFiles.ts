/**
 * Score and tab files the player opens from this device. alphaTab detects
 * the format from the file bytes, so the extension only gates what users
 * can pick.
 */
export const SCORE_EXTENSIONS = [
  '.gp3',
  '.gp4',
  '.gp5',
  '.gpx',
  '.gp',
  '.musicxml',
  '.xml',
  '.mxl',
] as const

/** Value for the `accept` attribute of a file input. */
export const SCORE_ACCEPT = SCORE_EXTENSIONS.join(',')

export const SCORE_EXTENSIONS_HINT = SCORE_EXTENSIONS.join(', ')

export const UNSUPPORTED_SCORE_MESSAGE =
  'Choose a Guitar Pro or MusicXML file (.gp3, .gp4, .gp5, .gpx, .gp, .musicxml, .xml or .mxl).'

/**
 * Files a song accepts: scores plus MIDI. alphaTab cannot read MIDI, so the
 * server converts a stored MIDI file to MusicXML before it is played. Keep
 * this list in step with the backend's TAB_FORMATS.
 */
export const SONG_FILE_EXTENSIONS = [...SCORE_EXTENSIONS, '.mid', '.midi'] as const

export const SONG_FILE_ACCEPT = SONG_FILE_EXTENSIONS.join(',')

export const UNSUPPORTED_SONG_FILE_MESSAGE =
  'Choose a Guitar Pro, MusicXML or MIDI file (.gp3, .gp4, .gp5, .gpx, .gp, .musicxml, .xml, .mxl, .mid or .midi).'

function hasExtension(name: string, extensions: readonly string[]): boolean {
  const dot = name.lastIndexOf('.')
  if (dot < 0) return false
  return extensions.includes(name.slice(dot).toLowerCase())
}

export function isScoreFileName(name: string): boolean {
  return hasExtension(name, SCORE_EXTENSIONS)
}

export function isSongFileName(name: string): boolean {
  return hasExtension(name, SONG_FILE_EXTENSIONS)
}

/** Short label for a stored format, as shown next to the file name. */
export function scoreFormatLabel(format: string): string {
  return format === 'musicxml' ? 'MusicXML' : format.toUpperCase()
}
