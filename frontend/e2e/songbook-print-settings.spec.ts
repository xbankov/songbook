import { expect, test, type Page, type Request } from '@playwright/test'

import { mockApi, songbook } from './fixtures'

const presets = [
  {
    id: 'compact-a4',
    name: 'Compact A4',
    settings: { paper_size: 'A4', font_size: 9, default_columns: 2 },
  },
  {
    id: 'campfire-a5',
    name: 'Campfire A5',
    settings: { paper_size: 'A5', font_size: 10, page_breaks: 'new_page' },
  },
]

const pdfPath = `/api/export/songbook/${songbook.id}/pdf`

/** Mock the presets and the PDF export; returns the export requests seen. */
async function mockPrintApi(page: Page): Promise<Request[]> {
  await mockApi(page)
  await page.route('**/api/songbooks/print-presets', (route) => route.fulfill({ json: presets }))
  const exports: Request[] = []
  await page.route(`**${pdfPath}`, (route) => {
    exports.push(route.request())
    return route.fulfill({
      contentType: 'application/pdf',
      body: '%PDF-1.4\n%%EOF\n',
    })
  })
  return exports
}

async function openPanel(page: Page) {
  await page.goto(`/songbooks/${songbook.id}`)
  await page.getByRole('button', { name: 'Print settings' }).click()
  await expect(page.getByRole('region', { name: 'Print settings' })).toBeVisible()
}

test.describe('songbook print settings', () => {
  test('applies a preset, changes a setting, saves and downloads the PDF', async ({ page }) => {
    const exports = await mockPrintApi(page)
    await openPanel(page)
    // The preview renders the PDF as soon as the panel opens.
    const preview = page.getByTitle('Songbook PDF preview')
    await expect(preview).toBeVisible()
    expect(exports).toHaveLength(1)
    const firstPreview = await preview.getAttribute('src')

    const panel = page.getByRole('region', { name: 'Print settings' })
    await panel.getByLabel('Preset').selectOption('campfire-a5')
    await expect(panel.getByLabel('Paper size')).toHaveValue('A5')
    await expect(panel.getByLabel('Font size (pt)')).toHaveValue('10')
    await panel.getByLabel('Font size (pt)').fill('14')
    await panel.getByLabel('Page numbers').selectOption('false')
    await panel.getByLabel('Cover page').selectOption('false')

    const put = page.waitForRequest(
      (req) => req.url().endsWith(`/api/songbooks/${songbook.id}`) && req.method() === 'PUT',
    )
    await panel.getByRole('button', { name: 'Save print settings' }).click()
    expect((await put).postDataJSON()).toEqual({
      print_settings: {
        paper_size: 'A5',
        font_size: 14,
        page_breaks: 'new_page',
        page_numbers: false,
        cover_page: false,
      },
    })
    await expect(panel.getByRole('status')).toHaveText('Saved')
    // Saving renders the preview again with the new settings.
    await expect.poll(() => exports.length).toBe(2)
    await expect(preview).not.toHaveAttribute('src', firstPreview ?? '')

    // Headless Chromium has no PDF viewer, so each preview load also fires a
    // download event. Wait for the download that is not a preview.
    const previews = [firstPreview, await preview.getAttribute('src')]
    const download = page.waitForEvent('download', (d) => !previews.includes(d.url()))
    await panel.getByRole('button', { name: 'Download PDF' }).click()
    expect((await download).suggestedFilename()).toBe(`${songbook.name}.pdf`)
    expect(exports).toHaveLength(3)
  })

  test('shows stored settings and clears them back to the defaults', async ({ page }) => {
    await mockPrintApi(page)
    await page.route(`**/api/songbooks/${songbook.id}`, async (route) => {
      if (route.request().method() === 'PUT') {
        return route.fulfill({ json: { ...songbook, ...route.request().postDataJSON() } })
      }
      return route.fulfill({
        json: { ...songbook, print_settings: { paper_size: 'Letter', chord_color: '#ff0000' } },
      })
    })
    await openPanel(page)
    const panel = page.getByRole('region', { name: 'Print settings' })
    await expect(panel.getByLabel('Paper size')).toHaveValue('Letter')
    await expect(panel.getByLabel('Chord colour')).toHaveValue('#ff0000')

    await panel.getByRole('button', { name: 'Use defaults' }).click()
    const put = page.waitForRequest((req) => req.method() === 'PUT')
    await panel.getByRole('button', { name: 'Save print settings' }).click()
    expect((await put).postDataJSON()).toEqual({ print_settings: {} })
    await expect(panel.getByLabel('Paper size')).toHaveValue('')
  })

  test('does not save a margin out of range', async ({ page }) => {
    await mockPrintApi(page)
    let saves = 0
    page.on('request', (req) => {
      if (req.method() === 'PUT') saves += 1
    })
    await openPanel(page)
    const panel = page.getByRole('region', { name: 'Print settings' })
    await panel.getByLabel('Margin (mm)').fill('50')
    await panel.getByRole('button', { name: 'Save print settings' }).click()
    await expect(panel.getByRole('alert')).toHaveText('Margin must be a whole number from 5 to 40')
    expect(saves).toBe(0)
  })

  test('saves booklet printing for A5 paper', async ({ page }) => {
    await mockPrintApi(page)
    await openPanel(page)
    const panel = page.getByRole('region', { name: 'Print settings' })
    await expect(panel.getByLabel('Booklet (A5 on A4)')).toHaveValue('')
    await expect(panel.getByText('flipping on the short edge')).toBeVisible()
    await panel.getByLabel('Paper size').selectOption('A5')
    await panel.getByLabel('Booklet (A5 on A4)').selectOption('true')

    const put = page.waitForRequest((req) => req.method() === 'PUT')
    await panel.getByRole('button', { name: 'Save print settings' }).click()
    expect((await put).postDataJSON()).toEqual({
      print_settings: { paper_size: 'A5', booklet: true },
    })
    await expect(panel.getByRole('status')).toHaveText('Saved')
  })

  test('saves long songs on a left page', async ({ page }) => {
    await mockPrintApi(page)
    await openPanel(page)
    const panel = page.getByRole('region', { name: 'Print settings' })
    const option = panel.getByLabel('Long songs on a left page')
    await expect(option).toHaveValue('')
    await expect(panel.getByText('needs no page turn')).toBeVisible()
    await option.selectOption('true')

    const put = page.waitForRequest((req) => req.method() === 'PUT')
    await panel.getByRole('button', { name: 'Save print settings' }).click()
    expect((await put).postDataJSON()).toEqual({
      print_settings: { long_songs_start_left: true },
    })
    await expect(panel.getByRole('status')).toHaveText('Saved')
  })

  test('does not save booklet printing on A4 paper', async ({ page }) => {
    await mockPrintApi(page)
    let saves = 0
    page.on('request', (req) => {
      if (req.method() === 'PUT') saves += 1
    })
    await openPanel(page)
    const panel = page.getByRole('region', { name: 'Print settings' })
    await panel.getByLabel('Paper size').selectOption('A4')
    await panel.getByLabel('Booklet (A5 on A4)').selectOption('true')
    await panel.getByRole('button', { name: 'Save print settings' }).click()
    await expect(panel.getByRole('alert')).toHaveText(
      'Booklet printing needs A5 paper in portrait orientation',
    )
    expect(saves).toBe(0)
  })

  test('shows the server error when saving fails', async ({ page }) => {
    await mockPrintApi(page)
    await page.route(`**/api/songbooks/${songbook.id}`, async (route) => {
      if (route.request().method() === 'PUT') {
        return route.fulfill({ status: 500, json: { detail: 'Database unavailable' } })
      }
      return route.fulfill({ json: songbook })
    })
    await openPanel(page)
    const panel = page.getByRole('region', { name: 'Print settings' })
    await panel.getByLabel('Paper size').selectOption('A5')
    await panel.getByRole('button', { name: 'Save print settings' }).click()
    await expect(panel.getByRole('alert')).toHaveText('Database unavailable')
    await expect(panel.getByRole('status')).toHaveCount(0)
  })

  test('asks to save changes before downloading the PDF', async ({ page }) => {
    await mockPrintApi(page)
    await openPanel(page)
    const panel = page.getByRole('region', { name: 'Print settings' })
    const download = panel.getByRole('button', { name: 'Download PDF' })
    const hint = panel.getByText('Unsaved changes: save them to download the PDF.')
    await expect(download).toBeEnabled()
    await expect(hint).toHaveCount(0)

    await panel.getByLabel('Paper size').selectOption('A5')
    await expect(download).toBeDisabled()
    await expect(hint).toBeVisible()
    // Going back to the stored value is not an unsaved change.
    await panel.getByLabel('Paper size').selectOption('')
    await expect(download).toBeEnabled()

    await panel.getByLabel('Margin (mm)').fill('20')
    await expect(download).toBeDisabled()
    await panel.getByRole('button', { name: 'Save print settings' }).click()
    await expect(panel.getByRole('status')).toHaveText('Saved')
    await expect(download).toBeEnabled()
    await expect(hint).toHaveCount(0)
  })

  test('keeps the newest preview when an older render finishes last', async ({ page }) => {
    await mockPrintApi(page)
    // Hold the first render back until the render after saving has finished.
    let releaseFirst = () => {}
    const firstReleased = new Promise<void>((resolve) => (releaseFirst = resolve))
    let renders = 0
    await page.route(`**${pdfPath}`, async (route) => {
      renders += 1
      const body = renders === 1 ? '%PDF-1.4\n% old\n' : '%PDF-1.4\n% new\n'
      if (renders === 1) await firstReleased
      return route.fulfill({ contentType: 'application/pdf', body })
    })
    await openPanel(page)
    const panel = page.getByRole('region', { name: 'Print settings' })
    await panel.getByLabel('Paper size').selectOption('A5')
    await panel.getByRole('button', { name: 'Save print settings' }).click()
    const preview = page.getByTitle('Songbook PDF preview')
    await expect(preview).toBeVisible()
    const newest = await preview.getAttribute('src')

    const oldResponse = page.waitForResponse((res) => res.url().endsWith(pdfPath))
    releaseFirst()
    await oldResponse
    await expect(panel.getByText('Rendering...')).toHaveCount(0)
    await expect(preview).toHaveAttribute('src', newest ?? '')
    const shown = await preview.evaluate((frame: HTMLIFrameElement) =>
      fetch(frame.src).then((res) => res.text()),
    )
    expect(shown).toContain('% new')
  })

  test('reports a preview that cannot be rendered', async ({ page }) => {
    await mockPrintApi(page)
    await page.route(`**${pdfPath}`, (route) =>
      route.fulfill({ status: 503, json: { detail: 'PDF rendering is not available' } }),
    )
    await openPanel(page)
    const panel = page.getByRole('region', { name: 'Print settings' })
    await expect(panel.getByRole('alert')).toHaveText('PDF rendering is not available')
    await expect(page.getByTitle('Songbook PDF preview')).toHaveCount(0)
  })
})
