import { expect, test } from '@playwright/test'

import { mockApi, song } from './fixtures'

const entries = [
  {
    index: 0,
    filename: 'riff.gp5',
    title: song.title,
    artist: song.artist,
    status: 'matched',
    song_id: song.id,
    same_as: null,
    error: null,
  },
  {
    index: 1,
    filename: 'ballad.gp',
    title: 'Ballad',
    artist: 'Band',
    status: 'new',
    song_id: null,
    same_as: null,
    error: null,
  },
  {
    index: 2,
    filename: 'ballad.gp3',
    title: 'Ballad',
    artist: 'Band',
    status: 'matched',
    song_id: null,
    same_as: 1,
    error: null,
  },
  {
    index: 3,
    filename: 'riff-copy.gp5',
    title: song.title,
    artist: song.artist,
    status: 'duplicate',
    song_id: song.id,
    same_as: null,
    error: null,
  },
  {
    index: 4,
    filename: 'broken.gpx',
    title: 'broken',
    artist: 'Unknown',
    status: 'unreadable',
    song_id: null,
    same_as: null,
    error: 'Could not read this Guitar Pro file: This is not a Guitar Pro 6 file.',
  },
]

test.describe('Guitar Pro collection import', () => {
  test('previews the files and imports the chosen files', async ({ page }) => {
    await mockApi(page)
    let selected: string | null = null
    let uploadedNames: string[] = []
    await page.route('**/api/songs/import/guitar-pro?*', (route) => {
      const url = new URL(route.request().url())
      const body = route.request().postDataBuffer()?.toString('latin1') ?? ''
      uploadedNames = [...body.matchAll(/filename="([^"]+)"/g)].map((m) => m[1])
      if (url.searchParams.get('dry_run') === 'true') {
        return route.fulfill({ json: { entries } })
      }
      selected = url.searchParams.get('selected')
      return route.fulfill({
        status: 201,
        json: {
          imported: [
            {
              index: 1,
              song_id: 'new-id',
              title: 'Ballad',
              artist: 'Band',
              new_song: true,
              existing_song: false,
            },
            {
              index: 2,
              song_id: 'new-id',
              title: 'Ballad',
              artist: 'Band',
              new_song: false,
              existing_song: false,
            },
          ],
          skipped: [],
        },
      })
    })

    await page.goto('/songs')
    await page.getByRole('button', { name: 'Bulk', exact: true }).click()
    await expect(page.getByRole('heading', { name: 'Guitar Pro collection' })).toBeVisible()
    await page
      .locator('.gp-file-input')
      .setInputFiles(['e2e/fixtures/open-string-study.gp', 'e2e/fixtures/two-track-study.gp'])

    const rows = page.locator('.gp-table tbody tr')
    await expect(rows).toHaveCount(5)
    expect(uploadedNames).toEqual(['open-string-study.gp', 'two-track-study.gp'])
    await expect(page.locator('.gp-summary')).toHaveText(
      '1 new, 2 matched, 1 duplicate, 1 unreadable',
    )
    await expect(rows.nth(0)).toContainText('adds to song')
    await expect(rows.nth(1)).toContainText('new song')
    await expect(rows.nth(3)).toContainText('already attached')
    await expect(rows.nth(4).locator('.gp-error')).toHaveText(
      'Could not read this Guitar Pro file: This is not a Guitar Pro 6 file.',
    )
    // New and matched files are chosen; duplicates and unreadable files cannot be.
    await expect(rows.nth(0).getByRole('checkbox')).toBeChecked()
    await expect(rows.nth(3).getByRole('checkbox')).toBeDisabled()
    await expect(rows.nth(4).getByRole('checkbox')).toBeDisabled()

    await page.getByRole('checkbox', { name: 'Import riff.gp5' }).uncheck()
    await page.getByRole('button', { name: 'Import 2 tabs' }).click()

    // ballad.gp3 joins the song made in this import, so no existing song changed.
    await expect(page.locator('.notice.success')).toHaveText(
      'Imported 2 tabs: 1 new song, 0 added to existing songs',
    )
    expect(selected).toBe('1,2')
    await expect(rows).toHaveCount(0)
  })

  test('lists rejected files in the summary', async ({ page }) => {
    await mockApi(page)
    const rejected = {
      index: 5,
      filename: 'riff-21.gp5',
      title: song.title,
      artist: song.artist,
      status: 'rejected',
      song_id: song.id,
      same_as: null,
      error: 'A song can have at most 20 tabs.',
    }
    await page.route('**/api/songs/import/guitar-pro?*', (route) =>
      route.fulfill({ json: { entries: [...entries, rejected] } }),
    )

    await page.goto('/songs')
    await page.getByRole('button', { name: 'Bulk', exact: true }).click()
    await page.locator('.gp-file-input').setInputFiles('e2e/fixtures/open-string-study.gp')

    await expect(page.locator('.gp-summary')).toHaveText(
      '1 new, 2 matched, 1 duplicate, 1 unreadable, 1 rejected',
    )
  })

  test('shows why an upload was refused', async ({ page }) => {
    await mockApi(page)
    await page.route('**/api/songs/import/guitar-pro?*', (route) =>
      route.fulfill({ status: 400, json: { detail: 'Too many files (max 500).' } }),
    )

    await page.goto('/songs')
    await page.getByRole('button', { name: 'Bulk', exact: true }).click()
    await page.locator('.gp-file-input').setInputFiles('e2e/fixtures/open-string-study.gp')

    await expect(page.locator('.notice.error')).toContainText('Too many files (max 500).')
    await expect(page.locator('.gp-table')).toHaveCount(0)
  })
})
