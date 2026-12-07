/**
 * Score and tab files the song upload and the player accept. alphaTab
 * detects the format from the file bytes, so the extension only gates
 * what users can pick. Keep this list in step with the backend's
 * TAB_FORMATS.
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

export function isScoreFileName(name: string): boolean {
  const dot = name.lastIndexOf('.')
  if (dot < 0) return false
  const extension = name.slice(dot).toLowerCase()
  return (SCORE_EXTENSIONS as readonly string[]).includes(extension)
}

/** Short label for a stored format, as shown next to the file name. */
export function scoreFormatLabel(format: string): string {
  return format === 'musicxml' ? 'MusicXML' : format.toUpperCase()
}
