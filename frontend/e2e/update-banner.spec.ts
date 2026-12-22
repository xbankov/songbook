import { expect, test, type Page } from '@playwright/test'

import { asNativeApp, mockApi, mockNoRelease, updaterCalls } from './fixtures'

const server = 'https://songbook.example.test'
const latestRelease = 'https://api.github.com/repos/xbankov/songbook/releases/latest'
const download = 'https://github.com/xbankov/songbook/releases/download/v2.1.0'
const apkUrl = `${download}/songbook-v2.1.0.apk`

const release = {
  tag_name: 'v2.1.0',
  html_url: 'https://github.com/xbankov/songbook/releases/tag/v2.1.0',
  assets: [
    { name: 'songbook-v2.1.0.apk', size: 12_582_912, browser_download_url: apkUrl },
    {
      name: 'songbook-v2.1.0.apk.sha256',
      size: 85,
      browser_download_url: `${apkUrl}.sha256`,
    },
  ],
}

/** Serve `release` as GitHub's latest release and count the requests. */
async function mockLatestRelease(page: Page): Promise<string[]> {
  const requests: string[] = []
  await page.route(latestRelease, (route) => {
    requests.push(route.request().url())
    return route.fulfill({ headers: { 'Access-Control-Allow-Origin': '*' }, json: release })
  })
  return requests
}

test.describe('Update banner in the Android app', () => {
  test.beforeEach(async ({ page }) => {
    await mockApi(page)
  })

  test('offers a newer release once per launch and can be dismissed', async ({ page }) => {
    await asNativeApp(page, { serverUrl: server, versionName: '2.0.0' })
    const requests = await mockLatestRelease(page)

    await page.goto('/songs')
    const banner = page.locator('.update-banner')
    await expect(banner).toContainText('Version 2.1.0 is available.')
    await expect(banner.getByRole('button', { name: 'Update (12.0 MB)' })).toBeVisible()

    await page.getByRole('link', { name: 'Settings' }).click()
    await expect(page).toHaveURL(/\/settings$/)
    await expect(banner).toBeVisible()

    await banner.getByRole('button', { name: 'Later' }).click()
    await expect(banner).toHaveCount(0)
    expect(requests).toHaveLength(1)

    // A new launch soon after reuses GitHub's last answer.
    await page.reload()
    await expect(banner).toContainText('Version 2.1.0 is available.')
    expect(requests).toHaveLength(1)
  })

  test('downloads, verifies and hands the release to the Android installer', async ({ page }) => {
    await asNativeApp(page, { serverUrl: server, versionName: '2.0.0' })
    await mockLatestRelease(page)

    await page.goto('/songs')
    const banner = page.locator('.update-banner')
    await banner.getByRole('button', { name: 'Update (12.0 MB)' }).click()

    await expect(banner.getByRole('status')).toHaveText('Downloading version 2.1.0 62%')
    await expect(banner.getByRole('button')).toHaveCount(0)
    await expect(banner.getByRole('status')).toHaveText('Confirm the update in the Android dialog.')
    expect((await updaterCalls(page)).installRelease).toEqual([
      { url: apkUrl, checksumUrl: `${apkUrl}.sha256` },
    ])
  })

  test('explains a download that fails its checksum', async ({ page }) => {
    await asNativeApp(page, {
      serverUrl: server,
      versionName: '2.0.0',
      install: 'checksumMismatch',
    })
    await mockLatestRelease(page)

    await page.goto('/songs')
    const banner = page.locator('.update-banner')
    await banner.getByRole('button', { name: 'Update (12.0 MB)' }).click()

    await expect(banner.getByRole('alert')).toHaveText(
      'The downloaded update did not match its checksum, so it was not installed. Try again later.',
    )
    await expect(banner.getByRole('status')).toHaveText('Version 2.1.0 is available.')
    await expect(banner.getByRole('button', { name: 'Update (12.0 MB)' })).toBeVisible()
  })

  test('links to the settings screen when installing apps is not allowed', async ({ page }) => {
    await asNativeApp(page, { serverUrl: server, versionName: '2.0.0', install: 'notAllowed' })
    await mockLatestRelease(page)

    await page.goto('/songs')
    const banner = page.locator('.update-banner')
    await banner.getByRole('button', { name: 'Update (12.0 MB)' }).click()

    await expect(banner).toContainText('Android needs your permission')
    await expect(banner.getByRole('alert')).toHaveCount(0)
    await banner.getByRole('button', { name: 'Open settings' }).click()
    await expect.poll(async () => (await updaterCalls(page)).openInstallSettings).toBe(1)

    // After granting it, tapping Update again tries the install again.
    await banner.getByRole('button', { name: 'Update (12.0 MB)' }).click()
    await expect.poll(async () => (await updaterCalls(page)).installRelease.length).toBe(2)
  })

  test('shows nothing when the installed version is current', async ({ page }) => {
    await asNativeApp(page, { serverUrl: server, versionName: '2.1.0' })
    const requests = await mockLatestRelease(page)

    await page.goto('/songs')
    await expect.poll(() => requests.length).toBe(1)
    await expect(page.locator('.song-card').first()).toBeVisible()
    await expect(page.locator('.update-banner')).toHaveCount(0)
  })

  test('skips silently when GitHub has no release or cannot be reached', async ({ page }) => {
    await asNativeApp(page, { serverUrl: server, versionName: '2.0.0' })
    await mockNoRelease(page)

    await page.goto('/songs')
    await expect(page.locator('.song-card').first()).toBeVisible()
    await expect(page.locator('.update-banner')).toHaveCount(0)
    await expect(page.locator('.notice.error')).toHaveCount(0)

    await page.unroute('https://api.github.com/**')
    await page.route(latestRelease, (route) => route.abort('internetdisconnected'))
    await page.evaluate(() => localStorage.removeItem('update_check'))
    await page.reload()
    await expect(page.locator('.song-card').first()).toBeVisible()
    await expect(page.locator('.update-banner')).toHaveCount(0)
    await expect(page.locator('.notice.error')).toHaveCount(0)
  })

  test('checks GitHub again from Settings and offers the release found', async ({ page }) => {
    await asNativeApp(page, { serverUrl: server, versionName: '2.0.0' })
    // A recent launch found no release, so the banner stays hidden.
    await page.addInitScript(() => {
      if (!localStorage.getItem('update_check')) {
        localStorage.setItem(
          'update_check',
          JSON.stringify({ checkedAt: Date.now(), update: null }),
        )
      }
    })
    const requests = await mockLatestRelease(page)

    await page.goto('/settings')
    const banner = page.locator('.update-banner')
    const section = page.locator('.app-updates')
    await expect(section.getByRole('heading', { name: 'App Updates' })).toBeVisible()
    await expect(banner).toHaveCount(0)
    expect(requests).toHaveLength(0)

    await section.getByRole('button', { name: 'Check for updates' }).click()
    await expect(section.getByRole('status')).toHaveText(
      'Version 2.1.0 is available. Install it from the banner above.',
    )
    expect(requests).toHaveLength(1)
    await expect(banner.getByRole('button', { name: 'Update (12.0 MB)' })).toBeVisible()

    // A dismissed banner comes back with the next manual check.
    await banner.getByRole('button', { name: 'Later' }).click()
    await expect(banner).toHaveCount(0)
    await section.getByRole('button', { name: 'Check for updates' }).click()
    await expect(banner).toContainText('Version 2.1.0 is available.')
    expect(requests).toHaveLength(2)
  })

  test('says when the app is up to date or GitHub cannot be reached', async ({ page }) => {
    await asNativeApp(page, { serverUrl: server, versionName: '2.1.0' })
    await mockLatestRelease(page)

    await page.goto('/settings')
    const section = page.locator('.app-updates')
    await section.getByRole('button', { name: 'Check for updates' }).click()
    await expect(section.getByRole('status')).toHaveText('Songbook is up to date.')

    await page.unroute(latestRelease)
    await page.route(latestRelease, (route) => route.abort('internetdisconnected'))
    await section.getByRole('button', { name: 'Check for updates' }).click()
    await expect(section.locator('.notice.error')).toHaveText(
      'Could not reach GitHub to check for updates. Try again later.',
    )
    await expect(section.getByRole('button', { name: 'Check for updates' })).toBeEnabled()
    await expect(page.locator('.update-banner')).toHaveCount(0)
  })

  test('does not check for updates in the web app', async ({ page }) => {
    const requests = await mockLatestRelease(page)

    await page.goto('/songs')
    await expect(page.locator('.song-card').first()).toBeVisible()
    await expect(page.locator('.update-banner')).toHaveCount(0)
    expect(requests).toHaveLength(0)

    await page.goto('/settings')
    await expect(page.getByRole('heading', { name: 'Account' })).toBeVisible()
    await expect(page.locator('.app-updates')).toHaveCount(0)
  })
})
