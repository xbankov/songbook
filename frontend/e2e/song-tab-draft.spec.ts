import { expect, test } from '@playwright/test'

import { mockApi, song } from './fixtures'

test.describe('ChordPro draft from a Guitar Pro file', () => {
  test('fills the new song form for review and saves only on Save', async ({ page }) => {
    const posted: unknown[] = []
    await mockApi(page)
    await page.route('**/api/songs', async (route) => {
      if (route.request().method() === 'POST') {
        posted.push(route.request().postDataJSON())
        return route.fulfill({ status: 201, json: song })
      }
      return route.fallback()
    })

    await page.goto('/songs/new')
    await page
      .getByLabel('Start from a Guitar Pro file')
      .setInputFiles('e2e/fixtures/lyrics-chords-study.gp')

    await expect(page.locator('.notice.info')).toHaveText(
      'Draft from lyrics-chords-study.gp. Review it, then save.',
    )
    const inputs = page.locator('.edit-form input[type="text"]')
    await expect(inputs.nth(0)).toHaveValue('Lyrics and Chords Study')
    await expect(inputs.nth(1)).toHaveValue('Songbook')
    await expect(page.getByPlaceholder('e.g. G, Am')).toHaveValue('G')
    await expect(page.locator('.editor-textarea')).toHaveValue(
      /\[G\]Sunny \[C\]morn\[G\]ing on \[D\]the hill, \[Em\]wake up/,
    )
    expect(posted).toHaveLength(0)

    await page.getByRole('button', { name: 'Save' }).click()

    await expect(page).toHaveURL(new RegExp(`/songs/${song.id}\\?created=1$`))
    expect(posted).toHaveLength(1)
    expect(posted[0]).toMatchObject({
      title: 'Lyrics and Chords Study',
      key: 'G',
      metadata_: { derived_from_tab: 'lyrics-chords-study.gp' },
    })
  })

  test('guesses chords from the notes and marks the uncertain ones', async ({ page }) => {
    await mockApi(page)
    await page.goto('/songs/new')
    await page
      .getByLabel('Start from a Guitar Pro file')
      .setInputFiles('e2e/fixtures/open-string-study.gp')

    await expect(page.locator('.notice.info')).toContainText(
      'The chords were guessed from the notes; check them in the editor. 1 uncertain chord is marked with ?.',
    )
    await expect(page.locator('.editor-textarea')).toHaveValue('{tempo: 100}\n\n[Em] [G?]')
  })

  test('explains when the file has no lyrics, chord names or notes', async ({ page }) => {
    await mockApi(page)
    await page.goto('/songs/new')
    await page
      .getByLabel('Start from a Guitar Pro file')
      .setInputFiles('e2e/fixtures/rests-only-study.gp')

    await expect(page.locator('.notice.error')).toContainText(
      /no lyrics, chord names or notes.*#259/,
    )
    await expect(page.locator('.editor-textarea')).toHaveValue('')
  })

  test('rejects a file that is not a Guitar Pro tab', async ({ page }) => {
    await mockApi(page)
    await page.goto('/songs/new')
    await page
      .getByLabel('Start from a Guitar Pro file')
      .setInputFiles('e2e/fixtures/not-a-tab.txt')

    await expect(page.locator('.notice.error')).toHaveText(
      'Choose a Guitar Pro file (.gp3, .gp4, .gp5, .gpx or .gp).',
    )
  })

  test('keeps typed text when the user declines to replace it', async ({ page }) => {
    await mockApi(page)
    await page.goto('/songs/new')
    await page.locator('.edit-form input[type="text"]').nth(0).fill('My own title')
    page.once('dialog', (dialog) => dialog.dismiss())
    await page
      .getByLabel('Start from a Guitar Pro file')
      .setInputFiles('e2e/fixtures/lyrics-chords-study.gp')

    await expect(page.locator('.edit-form input[type="text"]').nth(0)).toHaveValue('My own title')
    await expect(page.locator('.editor-textarea')).toHaveValue('')
    await expect(page.locator('.notice.info')).toHaveCount(0)
  })

  for (const field of ['artist', 'key'] as const) {
    test(`asks before replacing a typed ${field}`, async ({ page }) => {
      await mockApi(page)
      await page.goto('/songs/new')
      const input =
        field === 'artist'
          ? page.locator('.edit-form input[type="text"]').nth(1)
          : page.getByPlaceholder('e.g. G, Am')
      await input.fill('Typed')
      let asked = false
      page.once('dialog', (dialog) => {
        asked = true
        return dialog.dismiss()
      })
      await page
        .getByLabel('Start from a Guitar Pro file')
        .setInputFiles('e2e/fixtures/lyrics-chords-study.gp')

      await expect.poll(() => asked).toBe(true)
      await expect(input).toHaveValue('Typed')
      await expect(page.locator('.notice.info')).toHaveCount(0)
    })
  }
})
