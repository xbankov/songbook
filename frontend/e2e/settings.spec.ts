import { expect, test } from '@playwright/test'

import { mockApi, settings } from './fixtures'

test.describe('Settings', () => {
  test('shows the version the app was built with', async ({ page }) => {
    await mockApi(page)

    await page.goto('/settings')

    // playwright.config.ts starts the dev server with VITE_APP_VERSION set.
    await expect(page.locator('.app-version')).toHaveText('Version 9.9.9-e2e')
  })
})

test.describe('Spotify link setting', () => {
  test('turns the automatic lookup off and back on', async ({ page }) => {
    await mockApi(page)
    const sent: unknown[] = []
    let current = { ...settings }
    await page.route('**/api/settings', (route) => {
      if (route.request().method() === 'PUT') {
        const update = route.request().postDataJSON()
        sent.push(update)
        current = { ...current, ...update }
      }
      return route.fulfill({ json: current })
    })

    await page.goto('/settings')
    const lookup = page.getByLabel('Find Spotify links for new and imported songs')
    await expect(lookup).toBeChecked()

    await lookup.uncheck()
    const savedMessage = page.locator('.spotify-lookup .saved-msg')
    await expect(savedMessage).toBeVisible()
    // The message goes away by itself, like the display section's one.
    await expect(savedMessage).toBeHidden({ timeout: 5000 })
    await expect(lookup).not.toBeChecked()
    await lookup.check()
    await expect(lookup).toBeChecked()

    expect(sent).toEqual([{ find_spotify_links: false }, { find_spotify_links: true }])
  })

  test('shows a failed save and keeps the box as it was', async ({ page }) => {
    await mockApi(page)
    await page.route('**/api/settings', (route) =>
      route.request().method() === 'PUT'
        ? route.fulfill({ status: 500, json: { detail: 'The database is not reachable.' } })
        : route.fulfill({ json: settings }),
    )

    await page.goto('/settings')
    const lookup = page.getByLabel('Find Spotify links for new and imported songs')
    await lookup.click()

    await expect(page.locator('.spotify-lookup')).toContainText('The database is not reachable.')
    await expect(lookup).toBeChecked()
  })

  test('keeps unsaved display edits when the box is clicked', async ({ page }) => {
    await mockApi(page)
    const sent: unknown[] = []
    let current = { ...settings }
    await page.route('**/api/settings', (route) => {
      if (route.request().method() === 'PUT') {
        const update = route.request().postDataJSON()
        sent.push(update)
        current = { ...current, ...update }
      }
      return route.fulfill({ json: current })
    })

    await page.goto('/settings')
    const fontSize = page.locator('.display-settings input[type="number"]')
    await fontSize.fill('14')
    await page.getByLabel('Find Spotify links for new and imported songs').uncheck()
    await expect(page.locator('.spotify-lookup .saved-msg')).toBeVisible()
    await expect(fontSize).toHaveValue('14')

    await page.locator('.display-settings').getByRole('button', { name: 'Save' }).click()
    await expect.poll(() => sent).toEqual([{ find_spotify_links: false }, { font_size: 14 }])
  })
})
