import { expect, test } from '@playwright/test'

import { mockApi } from './fixtures'

test.describe('Guitar Pro tab player', () => {
  test('opens the tab player from the tools page', async ({ page }) => {
    await mockApi(page)
    await page.goto('/tools')

    await page.getByRole('link', { name: 'Open tab player' }).click()

    await expect(page).toHaveURL(/\/tools\/tab-player$/)
    await expect(page.getByRole('heading', { name: 'Guitar Pro tab player' })).toBeVisible()
  })

  test('renders a local tab and prepares playback', async ({ page }) => {
    await mockApi(page)
    await page.goto('/tools/tab-player')

    await expect(page.getByRole('heading', { name: 'Guitar Pro tab player' })).toBeVisible()
    await page.getByLabel('Guitar Pro file').setInputFiles('e2e/fixtures/open-string-study.gp')

    await expect(page.getByText('open-string-study.gp')).toBeVisible()
    await expect(page.locator('.at-surface')).toBeVisible({ timeout: 20_000 })
    await expect(page.locator('.score-meta strong')).toHaveText('Open String Study')
    await expect(page.getByRole('button', { name: 'Play' })).toBeEnabled({ timeout: 20_000 })
  })

  test('rejects a file that is not a Guitar Pro tab', async ({ page }) => {
    await mockApi(page)
    await page.goto('/tools/tab-player')

    await page.getByLabel('Guitar Pro file').setInputFiles('e2e/fixtures/not-a-tab.txt')

    await expect(page.getByRole('alert')).toContainText('Choose a Guitar Pro file')
    await expect(page.getByRole('button', { name: 'Play' })).toHaveCount(0)
  })
})
