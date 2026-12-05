import { expect, test } from '@playwright/test'

import { mockApi } from './fixtures'

test.describe('Login', () => {
  test('shows the wait message after too many failed attempts', async ({ page }) => {
    await mockApi(page, { authenticated: false })
    const detail = 'Too many failed sign-in attempts. Try again in 42 seconds.'
    await page.route('**/api/auth/login', (route) =>
      route.fulfill({ status: 429, headers: { 'Retry-After': '42' }, json: { detail } }),
    )

    await page.goto('/login')
    await page.locator('input[type="text"]').fill('admin')
    await page.locator('input[type="password"]').fill('guess')
    await page.getByRole('button', { name: 'Sign In' }).click()

    await expect(page.locator('.login-card .error')).toHaveText(detail)
    await expect(page).toHaveURL(/\/login$/)
    const auth = await page.evaluate(() => localStorage.getItem('auth'))
    expect(auth).toBeNull()
  })
})
