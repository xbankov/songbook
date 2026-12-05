import { expect, test, type Page } from '@playwright/test'

import { mockApi, song } from './fixtures'

// A recorder that yields one small chunk, so the test needs no microphone.
async function fakeRecorder(page: Page) {
  await page.addInitScript(() => {
    const stream = { getTracks: () => [{ stop() {} }] }
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: { getUserMedia: async () => stream },
    })
    class FakeRecorder {
      state = 'inactive'
      ondataavailable: ((event: { data: Blob }) => void) | null = null
      onstop: (() => void) | null = null
      start() {
        this.state = 'recording'
      }
      stop() {
        this.state = 'inactive'
        this.ondataavailable?.({ data: new Blob(['audio'], { type: 'audio/webm' }) })
        this.onstop?.()
      }
    }
    Object.defineProperty(window, 'MediaRecorder', {
      configurable: true,
      value: FakeRecorder,
    })
  })
}

for (const { status, detail } of [
  { status: 415, detail: 'Choose an audio file (.mp3, .m4a, .aac, .ogg, .opus, .wav, .webm).' },
  { status: 413, detail: 'That file is too large. The limit is 50 MB.' },
]) {
  test(`shows the server message when an audio upload fails with ${status}`, async ({
    page,
  }) => {
    await fakeRecorder(page)
    await mockApi(page)
    let uploads = 0
    await page.route(`**/api/songs/${song.id}/audio`, (route) => {
      if (route.request().method() !== 'POST') return route.fallback()
      uploads += 1
      return route.fulfill({ status, json: { detail } })
    })

    await page.goto(`/songs/${song.id}`)
    await page.getByRole('button', { name: 'Record Audio' }).click()
    await page.getByRole('button', { name: 'Stop Recording' }).click()

    await expect(page.getByText(detail)).toBeVisible()
    await expect(page.getByRole('button', { name: 'Record Audio' })).toBeVisible()
    await expect(page.locator('audio')).toHaveCount(0)
    expect(uploads).toBe(1)
  })
}
