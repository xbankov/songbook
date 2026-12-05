import { expect, test } from '@playwright/test'

import { mockApi } from './fixtures'

test.describe('Settings', () => {
  test('shows the version the app was built with', async ({ page }) => {
    await mockApi(page)

    await page.goto('/settings')

    // playwright.config.ts starts the dev server with VITE_APP_VERSION set.
    await expect(page.locator('.app-version')).toHaveText('Version 9.9.9-e2e')
  })
})
