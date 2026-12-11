import { describe, expect, it } from 'vitest'

import { fromPrintSettingsForm, samePrintSettingsForm, toPrintSettingsForm } from './printSettings'

describe('print settings form', () => {
  it('shows unset values as defaults', () => {
    const form = toPrintSettingsForm({})
    expect(Object.values(form).every((value) => value === '')).toBe(true)
    expect(fromPrintSettingsForm(form)).toEqual({})
  })

  it('round-trips every kind of value', () => {
    const settings = {
      paper_size: 'A5',
      orientation: 'landscape',
      margin_mm: 12,
      font_size: 16,
      chord_weight: 'normal',
      chord_color: '#000000',
      page_numbers: false,
      cover_page: false,
      table_of_contents: true,
      page_breaks: 'keep_together',
      section_labels: 'hidden',
      default_columns: 2,
    } as const
    const form = toPrintSettingsForm(settings)
    expect(form.page_numbers).toBe('false')
    expect(form.cover_page).toBe('false')
    expect(form.margin_mm).toBe('12')
    expect(fromPrintSettingsForm(form)).toEqual(settings)
  })

  it('leaves out cleared fields and trims spaces', () => {
    const form = toPrintSettingsForm({ paper_size: 'A4', font_size: 10 })
    form.paper_size = ''
    form.font_size = ' 11 '
    expect(fromPrintSettingsForm(form)).toEqual({ font_size: 11 })
  })

  it.each([
    ['margin_mm', '7.5', 'Margin must be a whole number from 5 to 40'],
    ['margin_mm', '41', 'Margin must be a whole number from 5 to 40'],
    ['font_size', '5', 'Font size must be a whole number from 6 to 24'],
    ['font_size', 'big', 'Font size must be a whole number from 6 to 24'],
  ] as const)('rejects %s = %s', (key, value, error) => {
    const form = toPrintSettingsForm({})
    form[key] = value
    expect(() => fromPrintSettingsForm(form)).toThrow(error)
  })

  it('compares forms by their values', () => {
    const saved = toPrintSettingsForm({ margin_mm: 12, paper_size: 'A5' })
    // A number input gives a number, and text may carry spaces.
    const edited = { ...saved, margin_mm: 12 as unknown as string, paper_size: ' A5 ' }
    expect(samePrintSettingsForm(saved, edited)).toBe(true)
    expect(samePrintSettingsForm(saved, { ...saved, margin_mm: '13' })).toBe(false)
    expect(samePrintSettingsForm(saved, { ...saved, chord_color: '#ff0000' })).toBe(false)
  })
})
