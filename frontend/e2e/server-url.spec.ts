import { expect, test, type Page } from '@playwright/test'

import { mockApi, song } from './fixtures'

const server = 'https://songbook.example.test'

/** Make the page look like the Capacitor app, whose native bridge defines this. */
async function asNativeApp(page: Page, serverUrl?: string) {
  await page.addInitScript((url) => {
    ;(window as unknown as { Capacitor: unknown }).Capacitor = { isNativePlatform: () => true }
    if (url && !localStorage.getItem('server_url')) localStorage.setItem('server_url', url)
  }, serverUrl)
}

test.describe('Server address in the Android app', () => {
  test('asks for the server first, checks it, then signs in against it', async ({ page }) => {
    await mockApi(page, { authenticated: false })
    await asNativeApp(page)
    const healthChecks: string[] = []
    await page.route(`${server}/api/health`, (route) => {
      healthChecks.push(route.request().url())
      return route.fulfill({
        json: { status: 'ok', version: '1.0.0' },
      })
    })
    await page.route(`${server}/api/auth/login`, (route) => {
      return route.fulfill({
        json: { access_token: 'native-token', token_type: 'bearer' },
      })
    })

    await page.goto('/songs')
    await expect(page).toHaveURL(/\/server$/)

    await page.getByLabel('Server endpoint URL').fill('songbook.example.test/')
    await page.getByRole('button', { name: 'Connect' }).click()

    await expect(page).toHaveURL(/\/login$/)
    expect(healthChecks).toEqual([`${server}/api/health`])
    expect(await page.evaluate(() => localStorage.getItem('server_url'))).toBe(server)
    await expect(page.locator('.server-url')).toHaveText(server)

    const login = page.waitForRequest(
      (request) => request.url() === `${server}/api/auth/login` && request.method() === 'POST',
    )
    await page.locator('input[type="text"]').fill('admin')
    await page.locator('input[type="password"]').fill('secret')
    await page.getByRole('button', { name: 'Sign In' }).click()
    await login
    await expect(page).toHaveURL(/\/songs$/)
  })

  test('explains why a server cannot be used and keeps the user on the screen', async ({
    page,
  }) => {
    await mockApi(page, { authenticated: false })
    await asNativeApp(page)
    await page.route(`${server}/api/health`, (route) => route.abort('connectionrefused'))

    await page.goto('/server')

    await page.getByLabel('Server endpoint URL').fill('http://songbook.example.test')
    await page.getByRole('button', { name: 'Connect' }).click()
    await expect(page.getByRole('alert')).toContainText('Use an https:// address')

    await page.getByLabel('Server endpoint URL').fill(server)
    await page.getByRole('button', { name: 'Connect' }).click()
    await expect(page.getByRole('alert')).toContainText(`Could not reach ${server}`)
    await expect(page).toHaveURL(/\/server$/)
    expect(await page.evaluate(() => localStorage.getItem('server_url'))).toBeNull()
  })

  test('loads songs from the configured server and can change it in Settings', async ({ page }) => {
    await mockApi(page)
    await asNativeApp(page, server)
    const other = 'https://other.example.test'
    await page.route(`${other}/api/health`, (route) =>
      route.fulfill({
        json: { status: 'ok', version: '1.0.0' },
      }),
    )
    const songRequests: string[] = []
    page.on('request', (request) => {
      if (new URL(request.url()).pathname === '/api/songs') songRequests.push(request.url())
    })

    await page.goto('/songs')
    await expect(page.getByText(song.title)).toBeVisible()
    expect(songRequests.length).toBeGreaterThan(0)
    expect(songRequests.every((url) => url.startsWith(`${server}/api/songs`))).toBe(true)

    await page.goto('/settings')
    await expect(page.locator('.server-url')).toHaveText(server)
    await page.getByRole('link', { name: 'Change server' }).click()
    await expect(page.getByLabel('Server endpoint URL')).toHaveValue(server)
    await page.getByLabel('Server endpoint URL').fill(other)
    await page.getByRole('button', { name: 'Connect' }).click()

    // The old sign-in belongs to the old server.
    await expect(page).toHaveURL(/\/login$/)
    expect(await page.evaluate(() => localStorage.getItem('server_url'))).toBe(other)
    expect(await page.evaluate(() => localStorage.getItem('auth'))).toBeNull()
  })

  test('plays a song recording from the configured server', async ({ page }) => {
    await mockApi(page)
    await asNativeApp(page, server)
    await page.route(`${server}/api/songs/${song.id}`, (route) =>
      route.fulfill({ json: { ...song, metadata: { audio_file: `${song.id}.webm` } } }),
    )

    await page.goto(`/songs/${song.id}`)

    await expect(page.locator('audio')).toHaveAttribute(
      'src',
      `${server}/api/songs/${song.id}/audio`,
    )
  })

  test('the web app keeps calling its own origin and has no server screen', async ({ page }) => {
    await mockApi(page)
    const songRequests: string[] = []
    page.on('request', (request) => {
      if (new URL(request.url()).pathname === '/api/songs') songRequests.push(request.url())
    })

    await page.goto('/songs')
    await expect(page.getByText(song.title)).toBeVisible()
    expect(songRequests.every((url) => url.startsWith('http://127.0.0.1:5173/'))).toBe(true)

    await page.goto('/settings')
    await expect(page.getByRole('heading', { name: 'Server' })).toHaveCount(0)
  })
})
