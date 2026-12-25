import { expect, test, type Page } from '@playwright/test'

import { mockApi, settings, song, song2, songbook } from './fixtures'

/** Read one object store of the app's local library copy. */
function readLocal(page: Page, storeName: string, key?: string): Promise<unknown> {
  return page.evaluate(
    ({ storeName, key }) =>
      new Promise((resolve, reject) => {
        const open = indexedDB.open('songbook-library')
        open.onerror = () => reject(open.error)
        open.onsuccess = () => {
          const db = open.result
          if (!db.objectStoreNames.contains(storeName)) {
            db.close()
            resolve(null)
            return
          }
          const objects = db.transaction(storeName).objectStore(storeName)
          const request = key === undefined ? objects.getAllKeys() : objects.get(key)
          request.onerror = () => reject(request.error)
          request.onsuccess = () => {
            db.close()
            resolve(request.result ?? null)
          }
        }
      }),
    { storeName, key },
  )
}

/** Count the requests for library changes from now on. */
function countSyncRequests(page: Page): () => number {
  let count = 0
  page.on('request', (request) => {
    if (new URL(request.url()).pathname === '/api/sync/changes') count += 1
  })
  return () => count
}

test.describe('Offline library copy', () => {
  test('downloads the library and settings when the app opens', async ({ page }) => {
    await mockApi(page)
    await page.goto('/songs')

    await expect
      .poll(async () => ((await readLocal(page, 'songs')) as string[] | null)?.sort())
      .toEqual([song.id, song2.id].sort())
    expect(await readLocal(page, 'songbooks')).toEqual([songbook.id])
    await expect.poll(() => readLocal(page, 'meta', 'settings')).toEqual(settings)
    expect(await readLocal(page, 'meta', 'server')).toBe(new URL(page.url()).origin)
    await expect(page.locator('.library-sync-notice')).toHaveCount(0)
  })

  test('says when the library could not be downloaded', async ({ page }) => {
    await mockApi(page)
    await page.route('**/api/sync/changes**', (route) =>
      route.fulfill({ status: 503, json: { detail: 'Sync is unavailable' } }),
    )
    await page.goto('/songs')

    await expect(page.locator('.library-sync-notice')).toHaveText(
      'Updating the offline copy of your library failed: Sync is unavailable',
    )
  })

  test('removes the library copy on sign-out', async ({ page }) => {
    await mockApi(page, { seedAuthOnce: true })
    await page.goto('/songs')
    await expect.poll(async () => (await readLocal(page, 'songs')) as string[]).toHaveLength(2)

    await page.getByRole('button', { name: 'Logout' }).click()

    await expect(page).toHaveURL(/\/login$/)
    await expect.poll(() => readLocal(page, 'songs')).toEqual([])
    expect(await readLocal(page, 'meta')).toEqual([])
  })

  test('downloads changes again when the device is back online', async ({ page, context }) => {
    await mockApi(page, { seedAuthOnce: true })
    const syncRequests = countSyncRequests(page)
    await page.goto('/songs')
    await expect.poll(syncRequests).toBe(1)

    await context.setOffline(true)
    await context.setOffline(false)
    await expect.poll(syncRequests).toBe(2)

    await page.getByRole('button', { name: 'Logout' }).click()
    await expect(page).toHaveURL(/\/login$/)
    await context.setOffline(true)
    await context.setOffline(false)
    // Nothing visible happens when it works, so give a refresh time to start.
    await page.waitForTimeout(500)
    expect(syncRequests()).toBe(2)
  })

  test('opens a downloaded song and performance mode while offline', async ({ page, context }) => {
    await mockApi(page)
    await page.goto('/songs')
    await expect
      .poll(async () => (await readLocal(page, 'songs')) as string[] | null)
      .toHaveLength(2)
    // The dev server loads each page's code on first use; open the song page
    // once online so only the data has to come from the device.
    await page.locator('.song-card', { hasText: song.title }).click()
    await expect(page.locator('.song-title')).toHaveText(song.title)
    await expect(page.locator('.device-copy-notice')).toHaveCount(0)
    await page.goBack()

    await context.setOffline(true)
    await page.locator('.song-card', { hasText: song.title }).click()

    await expect(page.locator('.song-title')).toHaveText(song.title)
    await expect(page.locator('.device-copy-notice')).toContainText('You are offline')
    await expect(page.locator('.offline-badge')).toBeVisible()
    await page.getByRole('button', { name: 'Performance' }).click()
    await expect(page.locator('.play-stage .song-title')).toHaveText(song.title)
  })

  test('searches the downloaded library while offline', async ({ page, context }) => {
    await mockApi(page)
    await page.goto('/songs')
    await expect
      .poll(async () => (await readLocal(page, 'songs')) as string[] | null)
      .toHaveLength(2)
    await expect(page.locator('.device-copy-notice')).toHaveCount(0)

    await context.setOffline(true)
    await page.getByPlaceholder('Search songs...').fill('second')

    await expect(page.locator('.song-card')).toHaveCount(1)
    await expect(page.locator('.song-card')).toContainText(song2.title)
    await expect(page.locator('.device-copy-notice')).toContainText('You are offline')
    await expect(page.locator('.page-info')).toHaveText('1 songs')

    await page.getByPlaceholder('Search songs...').fill('')
    await expect(page.locator('.song-card')).toHaveCount(2)
  })

  test('says the library is not on the device when nothing was downloaded', async ({
    page,
    context,
  }) => {
    await mockApi(page)
    await page.route('**/api/sync/changes**', (route) =>
      route.fulfill({ status: 503, json: { detail: 'Sync is unavailable' } }),
    )
    await page.goto('/songs')
    await expect(page.locator('.library-sync-notice')).toBeVisible()
    await expect(page.locator('.song-card').first()).toBeVisible()

    await context.setOffline(true)
    await page.getByPlaceholder('Search songs...').fill('second')

    await expect(page.locator('.songs-page .error')).toHaveText(
      'Your library is not saved on this device yet. Connect to the internet to load it.',
    )
    await expect(page.locator('.song-card')).toHaveCount(0)
  })

  test('opens the downloaded songbooks while offline', async ({ page, context }) => {
    await mockApi(page)
    await page.goto('/songbooks')
    await expect
      .poll(async () => (await readLocal(page, 'songbooks')) as string[] | null)
      .toEqual([songbook.id])
    // Open the songbook page once online, so its code is loaded before going offline.
    await page.locator('.songbook-card', { hasText: songbook.name }).click()
    await expect(page.locator('h1')).toHaveText(songbook.name)
    await expect(page.locator('.device-copy-notice')).toHaveCount(0)
    await page.goBack()
    await expect(page.locator('.device-copy-notice')).toHaveCount(0)

    await context.setOffline(true)
    await page.locator('.songbook-card', { hasText: songbook.name }).click()

    await expect(page.locator('h1')).toHaveText(songbook.name)
    await expect(page.locator('.device-copy-notice')).toContainText('You are offline')
    await expect(page.locator('.entry-title')).toHaveText([song.title, song2.title])
    await page.locator('.entry-main', { hasText: song2.title }).click()
    await expect(page.locator('.entry-detail')).toContainText('Hello')

    await page.getByRole('link', { name: 'Back' }).click()
    await expect(page.locator('.songbook-card')).toHaveText([songbook.name + songbook.description])
    await expect(page.locator('.device-copy-notice')).toContainText(
      'These are the songbooks saved on this device',
    )
  })

  test('says the songbooks are not on the device when nothing was downloaded', async ({
    page,
    context,
  }) => {
    await mockApi(page)
    await page.route('**/api/sync/changes**', (route) =>
      route.fulfill({ status: 503, json: { detail: 'Sync is unavailable' } }),
    )
    await page.goto('/songbooks')
    await expect(page.locator('.library-sync-notice')).toBeVisible()
    // Open the songbook page once online, so its code is loaded before going offline.
    await page.locator('.songbook-card', { hasText: songbook.name }).click()
    await expect(page.locator('h1')).toHaveText(songbook.name)

    await context.setOffline(true)
    await page.getByRole('link', { name: 'Back' }).click()

    await expect(page.locator('.songbooks-page .notice.error')).toHaveText(
      'Your songbooks are not saved on this device yet. Connect to the internet to load them.',
    )
    await expect(page.locator('.songbook-card')).toHaveCount(0)
    await expect(page.locator('.empty')).toHaveCount(0)
  })
})
