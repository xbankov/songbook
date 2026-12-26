import { expect, test, type Page } from '@playwright/test'
import { mockApi, song, songbook } from './fixtures'

/** Serve deletes of the test song: the first `failures` answers are errors. */
async function mockDelete(page: Page, failures = 0) {
  const state = { calls: 0, deleted: false }
  await page.route(`**/api/songs/${song.id}`, (route) => {
    if (route.request().method() !== 'DELETE') return route.fallback()
    state.calls += 1
    if (state.calls <= failures) {
      return route.fulfill({ status: 503, json: { detail: 'Database unavailable' } })
    }
    state.deleted = true
    return route.fulfill({ status: 204 })
  })
  await page.route(/\/api\/songs(\?.*)?$/, (route) =>
    state.deleted
      ? route.fulfill({ json: [], headers: { 'X-Total-Count': '0' } })
      : route.fallback(),
  )
  return state
}

const scrolling = (page: Page) =>
  page.evaluate(() => getComputedStyle(document.documentElement).overflowY)

test.describe('confirmation dialog', () => {
  // The app must never fall back to the browser's own pop-up.
  test.beforeEach(async ({ page }) => {
    page.on('dialog', () => {
      throw new Error('The browser showed its own pop-up')
    })
    await mockApi(page)
  })

  test('cancels a delete from the library card in every way', async ({ page }) => {
    const state = await mockDelete(page)
    await page.goto('/songs')
    const trash = page.getByRole('button', { name: `Delete ${song.title}` }).first()
    const dialog = page.getByRole('dialog', { name: `Delete “${song.title}”?` })
    const box = await trash.boundingBox()
    expect(box!.width).toBeGreaterThanOrEqual(44)
    expect(box!.height).toBeGreaterThanOrEqual(44)

    await trash.click()
    await expect(dialog).toContainText('This cannot be undone.')
    await expect(dialog.getByRole('button', { name: 'Cancel' })).toBeFocused()
    expect(await scrolling(page)).toBe('hidden')
    // Enter on the focused button cancels: deleting takes a deliberate choice.
    await page.keyboard.press('Enter')
    await expect(dialog).toHaveCount(0)
    await expect(trash).toBeFocused()
    expect(await scrolling(page)).not.toBe('hidden')

    await trash.click()
    await page.keyboard.press('Escape')
    await expect(dialog).toHaveCount(0)
    await expect(trash).toBeFocused()

    await trash.click()
    await expect(dialog).toBeVisible()
    await page.mouse.click(5, 5)
    await expect(dialog).toHaveCount(0)

    expect(state.calls).toBe(0)
    await expect(page).toHaveURL('/songs')
    await expect(trash).toBeVisible()
  })

  test('keeps focus inside the dialog', async ({ page }) => {
    await page.goto(`/songs/${song.id}`)
    await page.getByRole('button', { name: `Delete ${song.title}` }).click()
    await expect(page.getByRole('dialog')).toBeVisible()
    for (let i = 0; i < 8; i++) {
      await page.keyboard.press('Tab')
      const outside = await page.evaluate(
        () =>
          document.activeElement !== document.body && !document.activeElement?.closest('dialog'),
      )
      expect(outside).toBe(false)
    }
  })

  test('deletes from the library card once confirmed', async ({ page }) => {
    await mockDelete(page)
    await page.goto('/songs')
    const card = page.locator('.song-card').filter({ hasText: song.title })
    await card.getByRole('button', { name: `Delete ${song.title}` }).click()
    await expect(card).toBeVisible()
    await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click()

    await expect(page.getByRole('dialog')).toHaveCount(0)
    await expect(card).toHaveCount(0)
    await expect(page.locator('.notice.success')).toHaveText('Song deleted')
  })

  test('shows a failed delete in the dialog and retries from the song page', async ({ page }) => {
    const state = await mockDelete(page, 1)
    await page.goto(`/songs/${song.id}`)
    await page.getByRole('button', { name: `Delete ${song.title}` }).click()
    const dialog = page.getByRole('dialog')
    await dialog.getByRole('button', { name: 'Delete' }).click()

    await expect(dialog.getByText('Database unavailable')).toBeVisible()
    await expect(page.locator('.song-title')).toHaveText(song.title)

    await dialog.getByRole('button', { name: 'Delete' }).click()
    await expect(page).toHaveURL('/songs')
    await expect(dialog).toHaveCount(0)
    expect(state.calls).toBe(2)
  })

  test('exports a copy without closing the dialog', async ({ page }) => {
    await page.route(`**/api/songs/${song.id}/export?*`, (route) =>
      route.fulfill({ contentType: 'text/plain', body: song.body }),
    )
    await page.goto(`/songs/${song.id}`)
    await page.getByRole('button', { name: `Delete ${song.title}` }).click()
    const download = page.waitForEvent('download')
    await page.getByRole('button', { name: 'Export a ChordPro copy first' }).click()
    expect((await download).suggestedFilename()).toBe(`${song.title}.cho`)
    await expect(page.getByRole('dialog')).toBeVisible()
  })

  test('keeps a listening link until its removal is confirmed and saved', async ({ page }) => {
    const url = 'https://example.org/listen'
    await page.route(`**/api/songs/${song.id}`, (route) =>
      route.fulfill({ json: { ...song, metadata: { listening_links: [{ url }] } } }),
    )
    let saves = 0
    await page.route(`**/api/songs/${song.id}/listening-links`, (route) => {
      saves += 1
      return saves === 1
        ? route.fulfill({ status: 503, json: { detail: 'Database unavailable' } })
        : route.fulfill({ json: { ...song, metadata: {} } })
    })
    await page.goto(`/songs/${song.id}`)
    const remove = page.getByRole('button', { name: 'Remove link: Open example.org' })
    const link = page.locator('.listening-link')
    const dialog = page.getByRole('dialog', { name: 'Remove the link “Open example.org”?' })

    await remove.click()
    await expect(dialog).toContainText(url)
    await dialog.getByRole('button', { name: 'Cancel' }).click()
    expect(saves).toBe(0)
    await expect(link).toHaveCount(1)

    await remove.click()
    await dialog.getByRole('button', { name: 'Remove' }).click()
    await expect(dialog.getByText('Database unavailable')).toBeVisible()
    await expect(link).toHaveCount(1)

    await dialog.getByRole('button', { name: 'Remove' }).click()
    await expect(link).toHaveCount(0)
    await expect(dialog).toHaveCount(0)
  })

  test('closes when the user goes back to another page', async ({ page }) => {
    await page.goto('/songs')
    await page.locator('.song-card').first().click()
    await expect(page).toHaveURL(`/songs/${song.id}`)
    await page.getByRole('button', { name: `Delete ${song.title}` }).click()
    await expect(page.getByRole('dialog')).toBeVisible()
    await page.goBack()
    await expect(page).toHaveURL('/songs')
    await expect(page.getByRole('dialog')).toHaveCount(0)
  })

  test('deletes a songbook once confirmed', async ({ page }) => {
    await page.goto(`/songbooks/${songbook.id}`)
    await page.getByRole('button', { name: `Delete ${songbook.name}` }).click()
    const dialog = page.getByRole('dialog', { name: `Delete “${songbook.name}”?` })
    await expect(dialog).toContainText('stay in your library')
    await dialog.getByRole('button', { name: 'Delete' }).click()
    await expect(page).toHaveURL('/songbooks')
  })
})
