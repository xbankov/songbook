import { expect, test, type Page } from '@playwright/test'

import { mockApi } from './fixtures'

async function installFakeTuner(
  page: Page,
  { deny = false, signal = true }: { deny?: boolean; signal?: boolean } = {},
) {
  await page.addInitScript(
    ({ denied, hasSignal }) => {
      class FakeAnalyser {
        fftSize = 2048
        connect() {}
        disconnect() {}
        getFloatTimeDomainData(array: Float32Array) {
          for (let index = 0; index < array.length; index += 1) {
            array[index] = hasSignal
              ? Math.sin((2 * Math.PI * 440 * index) / 44100) * 0.5
              : 0
          }
        }
      }

      class FakeSource {
        connect() {}
        disconnect() {}
      }

      class FakeAudioContext {
        sampleRate = 44100
        state = 'running'
        createMediaStreamSource() {
          return new FakeSource()
        }
        createAnalyser() {
          return new FakeAnalyser()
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
      Object.defineProperty(navigator, 'mediaDevices', {
        value: {
          getUserMedia: () =>
            denied
              ? Promise.reject(new DOMException('denied', 'NotAllowedError'))
              : Promise.resolve({ getTracks: () => [{ stop() {} }] }),
        },
        configurable: true,
      })
    },
    { denied: deny, hasSignal: signal },
  )
}

function tunerCard(page: Page) {
  return page.locator('.tool-card').filter({
    has: page.getByRole('heading', { name: 'Tuner' }),
  })
}

test.describe('Tuner', () => {
  test('detects a 440 Hz signal as A4', async ({ page }) => {
    await installFakeTuner(page)
    await mockApi(page)
    await page.goto('/tools')

    const card = tunerCard(page)
    await card.getByRole('button', { name: 'Start' }).click()

    await expect(card.locator('.tuner-note')).toHaveText('A4')
    await expect(card.locator('.tuner-cents')).toHaveText('0¢')
    await expect(card.locator('.tuner-frequency')).toContainText('440')

    await card.getByRole('button', { name: 'Stop' }).click()
    await expect(card.locator('.tuner-cents')).toHaveText('Stopped')
  })

  test('shows no signal for silence', async ({ page }) => {
    await installFakeTuner(page, { signal: false })
    await mockApi(page)
    await page.goto('/tools')

    const card = tunerCard(page)
    await card.getByRole('button', { name: 'Start' }).click()

    await expect(card.locator('.tuner-note')).toHaveText('—')
    await expect(card.locator('.tuner-cents')).toHaveText('No signal')
  })

  test('explains a denied microphone permission', async ({ page }) => {
    await installFakeTuner(page, { deny: true })
    await mockApi(page)
    await page.goto('/tools')

    const card = tunerCard(page)
    await card.getByRole('button', { name: 'Start' }).click()

    await expect(card.getByRole('alert')).toContainText('permission was denied')
  })

  test('shows preset strings and accepts an A4 reference', async ({ page }) => {
    await installFakeTuner(page)
    await mockApi(page)
    await page.goto('/tools')

    const card = tunerCard(page)
    await card.getByLabel('Instrument').selectOption('ukulele')
    await expect(card.locator('.tuner-strings')).toContainText('G4 · C4 · E4 · A4')

    await card.getByLabel('A4 reference frequency').fill('442')
    await card.getByLabel('A4 reference frequency').blur()
    await expect(card.getByLabel('A4 reference frequency')).toHaveValue('442')
  })
})
