import { expect, test, type Page } from '@playwright/test'

import { mockApi } from './fixtures'

/** A deterministic Web Audio stub: the tests only assert visible UI state. */
async function installFakeAudio(page: Page) {
  await page.addInitScript(() => {
    let now = 0
    window.setInterval(() => {
      now += 0.025
    }, 25)

    class FakeParam {
      setValueAtTime(_value: number, _time: number) {}
      exponentialRampToValueAtTime(_value: number, _time: number) {}
    }

    class FakeNode {
      gain = new FakeParam()
      frequency = new FakeParam()
      type = 'sine'
      onended: (() => void) | null = null
      connect(_node?: unknown) {}
      start(_when?: number) {}
      stop(_when?: number) {}
    }

    class FakeAudioContext {
      state = 'running'
      destination = {}
      get currentTime() {
        return now
      }
      createOscillator() {
        return new FakeNode()
      }
      createGain() {
        return new FakeNode()
      }
      resume() {
        return Promise.resolve()
      }
      close() {
        return Promise.resolve()
      }
    }

    Object.defineProperty(window, 'AudioContext', {
      value: FakeAudioContext,
      configurable: true,
    })
  })
}

test.describe('Practice tools', () => {
  test('opens the tools page from the nav and starts the metronome', async ({ page }) => {
    await installFakeAudio(page)
    await mockApi(page)
    await page.goto('/songs')

    await page.getByRole('link', { name: 'Tools' }).click()

    await expect(page).toHaveURL(/\/tools$/)
    await expect(page.getByRole('heading', { name: 'Practice tools' })).toBeVisible()
    await expect(page.locator('.beat-dot')).toHaveCount(4)

    await page.getByRole('button', { name: 'Start' }).click()

    await expect(page.getByRole('button', { name: 'Stop' })).toBeVisible()
    await expect(page.getByRole('status')).toContainText('Running at 100 BPM')
    await expect(page.locator('.beat-dot').first()).toHaveClass(/active/)

    await page.getByRole('button', { name: 'Stop' }).click()

    await expect(page.getByRole('button', { name: 'Start' })).toBeVisible()
    await expect(page.getByRole('status')).toContainText('Stopped')
  })

  test('changes the tempo and remembers it after a reload', async ({ page }) => {
    await installFakeAudio(page)
    await mockApi(page)
    await page.goto('/tools')

    const bpm = page.getByLabel('Tempo (BPM)')
    await bpm.fill('140')
    await bpm.blur()

    await expect(page.locator('.tempo-value')).toHaveText('140')
    const saved = await page.evaluate(() =>
      JSON.parse(localStorage.getItem('metronome:settings') ?? '{}'),
    )
    expect(saved.bpm).toBe(140)

    await page.reload()

    await expect(page.locator('.tempo-value')).toHaveText('140')
    await expect(page.getByLabel('Tempo (BPM)')).toHaveValue('140')
  })

  test('changes the measure, accent and taps a tempo', async ({ page }) => {
    await installFakeAudio(page)
    await mockApi(page)
    await page.goto('/tools')

    await page.getByLabel('Beats per measure').selectOption('3')
    await expect(page.locator('.beat-dot')).toHaveCount(3)

    const accent = page.getByLabel('Accent beat 1')
    await expect(accent).toBeChecked()
    await accent.uncheck()

    const bpm = page.getByLabel('Tempo (BPM)')
    await bpm.fill('60')
    await bpm.blur()
    await expect(bpm).toHaveValue('60')

    const tap = page.getByRole('button', { name: 'Tap tempo' })
    const taps: number[] = []
    for (let index = 0; index < 3; index += 1) {
      await tap.click()
      taps.push(await page.evaluate(() => performance.now()))
      if (index < 2) await page.waitForTimeout(400)
    }

    const intervals = taps.slice(1).map((time, index) => time - taps[index])
    const average = intervals.reduce((total, interval) => total + interval, 0) / intervals.length
    const expected = 60000 / average
    const tapped = Number(await bpm.inputValue())
    expect(Math.abs(tapped - expected)).toBeLessThanOrEqual(12)

    const saved = await page.evaluate(() =>
      JSON.parse(localStorage.getItem('metronome:settings') ?? '{}'),
    )
    expect(saved.beats).toBe(3)
    expect(saved.accent).toBe(false)
  })

  test('keeps the pulse inside a shortened measure', async ({ page }) => {
    await installFakeAudio(page)
    await mockApi(page)
    await page.goto('/tools')

    await page.getByRole('button', { name: 'Start' }).click()
    await expect(page.locator('.beat-dot.active')).toHaveCount(1)

    await page.getByLabel('Beats per measure').selectOption('2')

    await expect(page.locator('.beat-dot')).toHaveCount(2)
    await expect(page.locator('.beat-dot.active')).toHaveCount(1)
  })

  test('merges settings changed in two tabs', async ({ context }) => {
    const first = await context.newPage()
    const second = await context.newPage()
    await installFakeAudio(first)
    await installFakeAudio(second)
    await mockApi(first)
    await mockApi(second)
    await first.goto('/tools')
    await second.goto('/tools')

    const bpm = first.getByLabel('Tempo (BPM)')
    await bpm.fill('140')
    await bpm.blur()
    await expect(first.locator('.tempo-value')).toHaveText('140')

    await second.getByLabel('Beats per measure').selectOption('3')
    await expect(second.locator('.beat-dot')).toHaveCount(3)

    await first.reload()
    await expect(first.locator('.tempo-value')).toHaveText('140')
    await expect(first.getByLabel('Beats per measure')).toHaveValue('3')
  })

  test('warns when settings cannot be saved', async ({ page }) => {
    await installFakeAudio(page)
    await page.addInitScript(() => {
      const original = Storage.prototype.setItem
      Storage.prototype.setItem = function (key: string, value: string) {
        if (key === 'metronome:settings') throw new Error('quota exhausted')
        return original.call(this, key, value)
      }
    })
    await mockApi(page)
    await page.goto('/tools')

    const bpm = page.getByLabel('Tempo (BPM)')
    await bpm.fill('140')
    await bpm.blur()

    await expect(page.getByRole('status')).toContainText('could not be saved')
  })
})
