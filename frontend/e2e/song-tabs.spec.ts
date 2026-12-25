import { expect, test } from '@playwright/test'

import { mockApi, song } from './fixtures'

const tab = {
  id: '99999999-9999-9999-9999-999999999999',
  song_id: song.id,
  filename: 'riff.gp5',
  format: 'gp5',
  size: 2846,
  is_default: true,
  created_at: '2026-12-01T10:00:00Z',
}

test.describe('Song scores and tabs', () => {
  test('lists a stored tab and opens it in the player', async ({ page }) => {
    await mockApi(page)
    await page.route(`**/api/songs/${song.id}/tabs`, (route) => {
      if (route.request().method() === 'GET') {
        return route.fulfill({ json: [tab] })
      }
      return route.fallback()
    })
    await page.route(`**/api/songs/${song.id}/tabs/${tab.id}/score`, (route) =>
      route.fulfill({
        path: 'e2e/fixtures/open-string-study.gp',
        contentType: 'application/octet-stream',
      }),
    )

    await page.goto(`/songs/${song.id}`)

    await expect(page.getByRole('heading', { name: 'Scores and tabs' })).toBeVisible()
    await expect(page.getByText('riff.gp5')).toBeVisible()
    await expect(page.getByText('Default')).toBeVisible()

    await page.getByRole('link', { name: 'Play' }).click()

    await expect(page).toHaveURL(/\/tools\/tab-player\?song=/)
    await expect(page.locator('.tool-badge')).toHaveText('Private')
    await expect(page.locator('.score-meta strong')).toHaveText('Open String Study', {
      timeout: 20_000,
    })
    await expect(page.getByRole('button', { name: 'Play' })).toBeEnabled({
      timeout: 20_000,
    })
  })

  test('uploads a tab and makes it the default', async ({ page }) => {
    let tabs: (typeof tab)[] = []
    await mockApi(page)
    await page.route(`**/api/songs/${song.id}/tabs`, (route) => {
      if (route.request().method() === 'GET') {
        return route.fulfill({ json: tabs })
      }
      if (route.request().method() === 'POST') {
        const created = { ...tab, filename: 'open-string-study.gp', format: 'gp' }
        tabs = [created]
        return route.fulfill({ status: 201, json: created })
      }
      return route.fallback()
    })

    await page.goto(`/songs/${song.id}`)

    await expect(page.getByText('No scores or tabs yet.')).toBeVisible()
    await page.getByLabel('Add score or tab').setInputFiles('e2e/fixtures/open-string-study.gp')

    await expect(page.getByText('Added open-string-study.gp')).toBeVisible()
    await expect(page.locator('.tab-name')).toHaveText('open-string-study.gp')
    await expect(page.getByText('Default')).toBeVisible()
  })

  test('uploads a MusicXML score and plays it', async ({ page }) => {
    const score = {
      ...tab,
      filename: 'musicxml-study.musicxml',
      format: 'musicxml',
    }
    let tabs: (typeof tab)[] = []
    let uploadedName = ''
    await mockApi(page)
    await page.route(`**/api/songs/${song.id}/tabs`, (route) => {
      if (route.request().method() === 'GET') {
        return route.fulfill({ json: tabs })
      }
      if (route.request().method() === 'POST') {
        uploadedName =
          route
            .request()
            .postData()
            ?.match(/filename="([^"]+)"/)?.[1] ?? ''
        tabs = [score]
        return route.fulfill({ status: 201, json: score })
      }
      return route.fallback()
    })
    await page.route(`**/api/songs/${song.id}/tabs/${tab.id}/score`, (route) =>
      route.fulfill({
        path: 'e2e/fixtures/musicxml-study.musicxml',
        contentType: 'application/octet-stream',
      }),
    )

    await page.goto(`/songs/${song.id}`)
    await page.getByLabel('Add score or tab').setInputFiles('e2e/fixtures/musicxml-study.musicxml')

    await expect(page.getByText('Added musicxml-study.musicxml')).toBeVisible()
    expect(uploadedName).toBe('musicxml-study.musicxml')
    await expect(page.locator('.tab-meta')).toContainText('MusicXML')

    await page.getByRole('link', { name: 'Play' }).click()

    await expect(page.locator('.at-surface')).toBeVisible({ timeout: 20_000 })
    await expect(page.locator('.score-meta strong')).toHaveText('MusicXML Study', {
      timeout: 20_000,
    })
    const play = page.getByRole('button', { name: 'Play' })
    await expect(play).toBeEnabled({ timeout: 20_000 })
    await play.click()
    await expect(page.getByRole('button', { name: 'Pause' })).toBeVisible()
  })

  test('uploads a MIDI file, plays the conversion and keeps the original', async ({ page }) => {
    const midi = { ...tab, filename: 'midi-study.mid', format: 'midi', size: 140 }
    let tabs: (typeof tab)[] = []
    let uploadedName = ''
    await mockApi(page)
    await page.route(`**/api/songs/${song.id}/tabs`, (route) => {
      if (route.request().method() === 'GET') {
        return route.fulfill({ json: tabs })
      }
      if (route.request().method() === 'POST') {
        uploadedName =
          route
            .request()
            .postData()
            ?.match(/filename="([^"]+)"/)?.[1] ?? ''
        tabs = [midi]
        return route.fulfill({ status: 201, json: midi })
      }
      return route.fallback()
    })
    // The player asks for the server's MusicXML conversion; the download
    // returns the stored MIDI file unchanged.
    await page.route(`**/api/songs/${song.id}/tabs/${tab.id}/score`, (route) =>
      route.fulfill({
        path: 'e2e/fixtures/midi-study.musicxml',
        contentType: 'application/vnd.recordare.musicxml+xml',
      }),
    )
    await page.route(`**/api/songs/${song.id}/tabs/${tab.id}/file`, (route) =>
      route.fulfill({
        path: 'e2e/fixtures/midi-study.mid',
        contentType: 'application/octet-stream',
      }),
    )

    await page.goto(`/songs/${song.id}`)
    await page.getByLabel('Add score or tab').setInputFiles('e2e/fixtures/midi-study.mid')

    await expect(page.getByText('Added midi-study.mid')).toBeVisible()
    expect(uploadedName).toBe('midi-study.mid')
    await expect(page.locator('.tab-meta')).toContainText('MIDI')

    const downloadEvent = page.waitForEvent('download')
    await page.getByRole('button', { name: 'Download' }).click()
    expect((await downloadEvent).suggestedFilename()).toBe('midi-study.mid')

    await page.getByRole('link', { name: 'Play' }).click()

    await expect(page.locator('.score-meta strong')).toHaveText('MIDI Study', {
      timeout: 20_000,
    })
    await expect(page.getByRole('note')).toContainText('Converted from MIDI')
    await expect(page.getByRole('button', { name: 'Play' })).toBeEnabled({ timeout: 20_000 })

    const mixer = page.getByRole('group', { name: 'Track mixer' })
    const muteMelody = page.getByRole('button', { name: 'Mute Melody' })
    await muteMelody.click()
    await expect(muteMelody).toHaveAttribute('aria-pressed', 'true')
    await expect(mixer).toHaveAttribute('data-mutes', '0')
    const soloBass = page.getByRole('button', { name: 'Solo Bass' })
    await soloBass.click()
    await expect(soloBass).toHaveAttribute('aria-pressed', 'true')
    await expect(mixer).toHaveAttribute('data-solos', '1')
  })

  test('shows why the server rejected an upload', async ({ page }) => {
    await mockApi(page)
    await page.route(`**/api/songs/${song.id}/tabs`, (route) => {
      if (route.request().method() === 'GET') {
        return route.fulfill({ json: [] })
      }
      if (route.request().method() === 'POST') {
        return route.fulfill({
          status: 400,
          json: {
            detail:
              'This file is not a MusicXML score. Export the score as MusicXML and try again.',
          },
        })
      }
      return route.fallback()
    })

    await page.goto(`/songs/${song.id}`)
    await page.getByLabel('Add score or tab').setInputFiles('e2e/fixtures/not-musicxml.xml')

    await expect(page.getByText('This file is not a MusicXML score.')).toBeVisible()
    await expect(page.getByText('No scores or tabs yet.')).toBeVisible()
  })

  test('rejects a file that is not a score before uploading', async ({ page }) => {
    let posted = false
    await mockApi(page)
    await page.route(`**/api/songs/${song.id}/tabs`, (route) => {
      if (route.request().method() === 'POST') posted = true
      return route.fulfill({ json: [] })
    })

    await page.goto(`/songs/${song.id}`)
    await page.getByLabel('Add score or tab').setInputFiles('e2e/fixtures/not-a-tab.txt')

    await expect(page.getByText('Choose a Guitar Pro, MusicXML or MIDI file')).toBeVisible()
    expect(posted).toBe(false)
  })

  test('sets a default and deletes a tab', async ({ page }) => {
    const other = {
      ...tab,
      id: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
      filename: 'solo.gp5',
      is_default: false,
    }
    let tabs = [tab, other]
    await mockApi(page)
    await page.route(`**/api/songs/${song.id}/tabs`, (route) => {
      if (route.request().method() === 'GET') {
        return route.fulfill({ json: tabs })
      }
      return route.fallback()
    })
    await page.route(`**/api/songs/${song.id}/tabs/*`, (route) => {
      const tabId = new URL(route.request().url()).pathname.split('/').pop()
      if (route.request().method() === 'PATCH') {
        tabs = tabs.map((item) => ({ ...item, is_default: item.id === tabId }))
        return route.fulfill({ json: tabs.find((item) => item.id === tabId) })
      }
      if (route.request().method() === 'DELETE') {
        tabs = tabs.filter((item) => item.id !== tabId)
        return route.fulfill({ json: { status: 'ok' } })
      }
      return route.fallback()
    })

    await page.goto(`/songs/${song.id}`)
    const otherRow = page.locator('.tab-row').filter({ hasText: 'solo.gp5' })
    await otherRow.getByRole('button', { name: 'Set default' }).click()

    await expect(otherRow.locator('.tab-default')).toBeVisible()
    await expect(
      page.locator('.tab-row').filter({ hasText: 'riff.gp5' }).locator('.tab-default'),
    ).toHaveCount(0)

    await page
      .locator('.tab-row')
      .filter({ hasText: 'riff.gp5' })
      .getByRole('button', { name: 'Delete riff.gp5' })
      .click()
    await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click()

    await expect(page.locator('.tab-row')).toHaveCount(1)
    await expect(page.locator('.tab-row')).toContainText('solo.gp5')
  })
})
