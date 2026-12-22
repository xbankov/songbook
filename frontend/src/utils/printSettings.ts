import type { SongbookPrintSettings } from '../api/songbooks'

/**
 * The print settings form. Every field is a string because form controls
 * hold strings; an empty string means "use the default".
 */
export type PrintSettingsForm = Record<keyof Required<SongbookPrintSettings>, string>

export const PRINT_SETTING_KEYS = [
  'paper_size',
  'orientation',
  'margin_mm',
  'font_size',
  'chord_weight',
  'chord_color',
  'page_numbers',
  'cover_page',
  'table_of_contents',
  'page_breaks',
  'section_labels',
  'default_columns',
  'booklet',
  'long_songs_start_left',
] as const satisfies readonly (keyof SongbookPrintSettings)[]

// The same limits as the server, checked here so the user gets a clear
// message before saving.
const NUMBER_FIELDS: Partial<
  Record<keyof SongbookPrintSettings, { label: string; min: number; max: number }>
> = {
  margin_mm: { label: 'Margin', min: 5, max: 40 },
  font_size: { label: 'Font size', min: 6, max: 24 },
  default_columns: { label: 'Columns', min: 1, max: 2 },
}
const BOOLEAN_KEYS = new Set([
  'page_numbers',
  'cover_page',
  'table_of_contents',
  'booklet',
  'long_songs_start_left',
])

export function toPrintSettingsForm(settings: SongbookPrintSettings): PrintSettingsForm {
  const form = {} as PrintSettingsForm
  for (const key of PRINT_SETTING_KEYS) {
    const value = settings[key]
    form[key] = value === undefined || value === null ? '' : String(value)
  }
  return form
}

/** Whether two forms hold the same settings, ignoring number/string types and spaces. */
export function samePrintSettingsForm(a: PrintSettingsForm, b: PrintSettingsForm): boolean {
  // Vue's v-model gives a number for number inputs, despite the type.
  const value = (form: PrintSettingsForm, key: keyof PrintSettingsForm) =>
    String(form[key] ?? '').trim()
  return PRINT_SETTING_KEYS.every((key) => value(a, key) === value(b, key))
}

/**
 * Settings to store: only the fields the user set, so the rest keep
 * following the defaults. Throws an Error with a message for the user when
 * a number is out of range or the settings do not fit together.
 */
export function fromPrintSettingsForm(form: PrintSettingsForm): SongbookPrintSettings {
  const settings: Record<string, string | number | boolean> = {}
  for (const key of PRINT_SETTING_KEYS) {
    // Vue's v-model gives a number for number inputs, despite the type.
    const value = String(form[key] ?? '').trim()
    if (!value) continue
    const numberField = NUMBER_FIELDS[key]
    if (numberField) {
      const { label, min, max } = numberField
      const number = Number(value)
      if (!Number.isInteger(number) || number < min || number > max) {
        throw new Error(`${label} must be a whole number from ${min} to ${max}`)
      }
      settings[key] = number
    } else if (BOOLEAN_KEYS.has(key)) {
      settings[key] = value === 'true'
    } else {
      settings[key] = value
    }
  }
  if (
    settings.booklet === true &&
    (settings.paper_size !== 'A5' || settings.orientation === 'landscape')
  ) {
    throw new Error('Booklet printing needs A5 paper in portrait orientation')
  }
  return settings as SongbookPrintSettings
}
