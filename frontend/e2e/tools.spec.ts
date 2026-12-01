import { expect, test, type Page } from '@playwright/test'

import { mockApi, settings } from './fixtures'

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

/** A fake microphone whose analyser returns a steady sine wave. */
async function installFakeTuner(
  page: Page,
  {
    frequency = 440,
    amplitude = 0.5,
    deny = false,
    sampleRate = 48000,
    delay = 0,
  } = {},
) {
  await page.addInitScript(
    ({ frequency, amplitude, deny, sampleRate, delay }) => {
      const state = {
        frequency,
        amplitude,
        phase: 0,
        sampleRate,
        stops: 0,
        created: 0,
        contextState: 'running',
      }
      ;(window as unknown as { __tunerState: typeof state }).__tunerState = state
      Object.defineProperty(navigator, 'mediaDevices', {
        value: {
          getUserMedia: async () => {
            if (deny) {
              const error = new Error('denied')
              error.name = 'NotAllowedError'
              throw error
            }
            state.created += 1
            if (delay) {
              await new Promise((resolve) => setTimeout(resolve, delay))
            }
            const track = {
              stop() {
                state.stops += 1
              },
            }
            return { getTracks: () => [track] }
          },
        },
        configurable: true,
      })

      class FakeAnalyser {
        fftSize = 2048
        frequencyBinCount = 1024
        getFloatTimeDomainData(buffer: Float32Array) {
          if (state.contextState !== 'running') {
            buffer.fill(0)
            return
          }
          for (let index = 0; index < buffer.length; index += 1) {
            buffer[index] =
              state.amplitude *
              Math.sin(
                (2 * Math.PI * state.frequency * (state.phase + index)) /
                  state.sampleRate,
              )
          }
          state.phase += buffer.length
        }
        connect() {}
        disconnect() {}
      }

      class FakeSource {
        connect() {}
        disconnect() {}
      }

      class FakeAudioContext {
        sampleRate = state.sampleRate
        destination = {}
        get state() {
          return state.contextState
        }
        createMediaStreamSource() {
          return new FakeSource()
        }
        createAnalyser() {
          return new FakeAnalyser()
        }
        resume() {
          state.contextState = 'running'
          return Promise.resolve()
        }
        close() {
          state.contextState = 'closed'
          return Promise.resolve()
        }
      }

      Object.defineProperty(window, 'AudioContext', {
        value: FakeAudioContext,
        configurable: true,
      })
    },
    { frequency, amplitude, deny, sampleRate, delay },
  )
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

    await page.getByRole('button', { name: 'Start', exact: true }).click()

    await expect(page.getByRole('button', { name: 'Stop', exact: true })).toBeVisible()
    await expect(page.getByRole('status')).toContainText('Running at 100 BPM')
    await expect(page.locator('.beat-dot').first()).toHaveClass(/active/)

    await page.getByRole('button', { name: 'Stop', exact: true }).click()

    await expect(page.getByRole('button', { name: 'Start', exact: true })).toBeVisible()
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

    await page.getByRole('button', { name: 'Start', exact: true }).click()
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

  test('selects a key and shows its relative key and degrees', async ({ page }) => {
    await mockApi(page)
    await page.goto('/tools')

    await expect(page.getByRole('heading', { name: 'Circle of fifths' })).toBeVisible()
    await expect(page.locator('.circle-details h3')).toContainText('C')

    await page.getByRole('button', { name: 'Select D', exact: true }).click()

    await expect(page.locator('.circle-details h3')).toContainText('D')
    await expect(page.locator('.key-facts')).toContainText('Relative: Bm')
    await expect(page.locator('.key-facts')).toContainText('2 sharps')
    await expect(page.locator('.degree')).toHaveCount(7)
    await expect(page.locator('.degree').filter({ hasText: 'F#m' })).toHaveCount(1)
    await expect(page.locator('.ring-minor .segment.relative')).toContainText('Bm')
    await expect(page.getByRole('link', { name: 'Open songs' })).toHaveAttribute(
      'href',
      '/songs',
    )
  })

  test('selects a minor key with the keyboard', async ({ page }) => {
    await mockApi(page)
    await page.goto('/tools')

    const bMinor = page.getByRole('button', { name: 'Select Bm', exact: true })
    await bMinor.focus()
    await page.keyboard.press('Enter')

    await expect(page.locator('.circle-details h3')).toContainText('Bm')
    await expect(page.locator('.key-facts')).toContainText('Relative: D')
    await expect(page.locator('.key-facts')).toContainText('2 sharps')
    await expect(page.locator('.degree').filter({ hasText: 'C#dim' })).toHaveCount(1)
    await expect(page.locator('.ring-major .segment.relative')).toContainText('D')
  })

  test('applies the circle interval to the global transpose', async ({ page }) => {
    await mockApi(page)
    let saved: number | null = null
    await page.route('**/api/settings', async (route) => {
      if (route.request().method() === 'PUT') {
        const body = route.request().postDataJSON() as { transpose?: number }
        saved = body.transpose ?? null
        return route.fulfill({ json: { ...settings, ...body } })
      }
      return route.fulfill({ json: settings })
    })
    await page.goto('/tools')

    await page.getByRole('button', { name: 'Select D', exact: true }).click()
    await page.getByLabel('Transpose to').selectOption('A')

    await expect(page.locator('.interval-text')).toContainText('+7')
    await expect(page.locator('.interval-text')).toContainText('-5')

    await page.getByRole('button', { name: 'Set global transpose' }).click()

    await expect(page.locator('.helper-notice')).toContainText('-5')
    expect(saved).toBe(-5)

    await page.getByRole('button', { name: 'Reset', exact: true }).click()

    await expect(page.locator('.helper-notice')).toContainText('reset to 0')
    expect(saved).toBe(0)
  })

  test('spells chromatic keys diatonically', async ({ page }) => {
    await mockApi(page)
    await page.goto('/tools')

    await page.getByRole('button', { name: 'Select F#', exact: true }).click()
    await expect(page.locator('.degree').filter({ hasText: 'E#dim' })).toHaveCount(1)
    await expect(page.locator('.degree').filter({ hasText: 'Fdim' })).toHaveCount(0)

    await page.getByRole('button', { name: 'Select D#m', exact: true }).click()
    await expect(page.locator('.degree').filter({ hasText: 'E#dim' })).toHaveCount(1)
  })

  test('settings save does not overwrite a transpose changed elsewhere', async ({
    context,
  }) => {
    const settingsPage = await context.newPage()
    const toolsPage = await context.newPage()
    await mockApi(settingsPage)
    await mockApi(toolsPage)

    let globalSettings = { ...settings }
    let settingsPut: Record<string, unknown> | null = null
    for (const target of [settingsPage, toolsPage]) {
      await target.route('**/api/settings', async (route) => {
        if (route.request().method() === 'PUT') {
          const body = route.request().postDataJSON() as Record<string, unknown>
          if (target === settingsPage) settingsPut = body
          globalSettings = { ...globalSettings, ...body }
          return route.fulfill({ json: globalSettings })
        }
        return route.fulfill({ json: globalSettings })
      })
    }

    await settingsPage.goto('/settings')
    await toolsPage.goto('/tools')
    await toolsPage.getByRole('button', { name: 'Select D', exact: true }).click()
    await toolsPage.getByLabel('Transpose to').selectOption('A')
    await toolsPage.getByRole('button', { name: 'Set global transpose' }).click()
    await expect(toolsPage.locator('.helper-notice')).toContainText('-5')

    await settingsPage
      .locator('.setting-row')
      .filter({ hasText: 'Font:' })
      .locator('select')
      .selectOption('DejaVu')
    await settingsPage.getByRole('button', { name: 'Save' }).click()

    await expect(settingsPage.locator('.saved-msg')).toHaveText('Saved!')
    expect(settingsPut).not.toBeNull()
    expect(settingsPut).toHaveProperty('font', 'DejaVu')
    expect(settingsPut).not.toHaveProperty('transpose')
  })

  test('tunes an A4 and reports when it is in tune', async ({ page }) => {
    await installFakeTuner(page, { frequency: 440 })
    await mockApi(page)
    await page.goto('/tools')

    await page.getByRole('button', { name: 'Start tuner' }).click()

    await expect(page.locator('.tuner-note')).toHaveText('A4')
    await expect(page.locator('.tuner-frequency')).toHaveText('440.0 Hz')
    await expect(page.locator('.tuner-cents')).toHaveText('In tune')

    await page.getByRole('button', { name: 'Stop tuner' }).click()
    await expect(page.getByRole('button', { name: 'Start tuner' })).toBeVisible()
    const stoppedTracks = await page.evaluate(
      () =>
        (window as unknown as { __tunerState: { stops: number } }).__tunerState.stops,
    )
    expect(stoppedTracks).toBeGreaterThan(0)
  })

  test('shows cents and highlights the nearest guitar string', async ({ page }) => {
    await installFakeTuner(page, { frequency: 332 })
    await mockApi(page)
    await page.goto('/tools')

    await page.getByLabel('Instrument').selectOption('guitar')
    await expect(page.locator('.tuner-string')).toHaveCount(6)

    await page.getByRole('button', { name: 'Start tuner' }).click()

    await expect(page.locator('.tuner-note')).toHaveText('E4')
    await expect(page.locator('.tuner-cents')).toContainText('+12')
    await expect(page.locator('.tuner-string.active')).toHaveText('E4')

    await page.evaluate(() => {
      ;(
        window as unknown as { __tunerState: { frequency: number } }
      ).__tunerState.frequency = 440
    })
    await expect(page.locator('.tuner-note')).toHaveText('A4')
    await expect(page.locator('.tuner-string.active')).toHaveCount(0)
  })

  test('detects a low E at a 96 kHz sample rate', async ({ page }) => {
    await installFakeTuner(page, { frequency: 82.41, sampleRate: 96000 })
    await mockApi(page)
    await page.goto('/tools')

    await page.getByLabel('Instrument').selectOption('guitar')
    await page.getByRole('button', { name: 'Start tuner' }).click()

    await expect(page.locator('.tuner-note')).toHaveText('E2')
    await expect(page.locator('.tuner-string.active')).toHaveText('E2')
  })

  test('honours the A4 reference', async ({ page }) => {
    await installFakeTuner(page, { frequency: 442 })
    await mockApi(page)
    await page.goto('/tools')

    await page.getByRole('button', { name: 'Start tuner' }).click()
    await expect(page.locator('.tuner-cents')).not.toHaveText('In tune')

    const a4 = page.getByLabel('A4 reference')
    await a4.evaluate((element) => {
      const input = element as HTMLInputElement
      input.value = '442'
      input.dispatchEvent(new Event('change', { bubbles: true }))
    })

    await expect(page.locator('.tuner-cents')).toHaveText('In tune')
  })

  test('reports denied microphone access', async ({ page }) => {
    await installFakeTuner(page, { deny: true })
    await mockApi(page)
    await page.goto('/tools')

    await page.getByRole('button', { name: 'Start tuner' }).click()

    await expect(page.locator('.tool-error')).toContainText(
      'Microphone access was denied',
    )
    await expect(page.getByRole('button', { name: 'Try again' })).toBeVisible()
  })

  test('shows a clear no-signal state', async ({ page }) => {
    await installFakeTuner(page, { amplitude: 0 })
    await mockApi(page)
    await page.goto('/tools')

    await page.getByRole('button', { name: 'Start tuner' }).click()

    await expect(page.locator('.tuner-waiting')).toHaveText('Listening… play a note')
  })

  test('a cancelled start does not steal the retry microphone', async ({ page }) => {
    await installFakeTuner(page, { frequency: 440, delay: 300 })
    await mockApi(page)
    await page.goto('/tools')

    await page.getByRole('button', { name: 'Start tuner' }).click()
    await page.getByRole('button', { name: 'Cancel' }).click()
    await page.getByRole('button', { name: 'Start tuner' }).click()

    await expect(page.locator('.tuner-note')).toHaveText('A4')
    const state = await page.evaluate(() => {
      const tuner = (
        window as unknown as {
          __tunerState: { created: number; stops: number }
        }
      ).__tunerState
      return { created: tuner.created, stops: tuner.stops }
    })
    expect(state.created).toBeGreaterThanOrEqual(2)
    expect(state.stops).toBeGreaterThanOrEqual(1)
  })

  test('resumes a suspended context when the page becomes visible', async ({
    page,
  }) => {
    await installFakeTuner(page, { frequency: 440 })
    await mockApi(page)
    await page.goto('/tools')

    await page.getByRole('button', { name: 'Start tuner' }).click()
    await expect(page.locator('.tuner-note')).toHaveText('A4')

    await page.evaluate(() => {
      ;(
        window as unknown as { __tunerState: { contextState: string } }
      ).__tunerState.contextState = 'suspended'
    })
    await page.waitForTimeout(1000)
    await expect(page.locator('.tuner-waiting')).toBeVisible()

    await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
    await expect(page.locator('.tuner-note')).toHaveText('A4')
  })

  test('shows the open strings for each instrument preset', async ({ page }) => {
    await mockApi(page)
    await page.goto('/tools')

    const instrument = page.getByLabel('Instrument')
    for (const [preset, count] of [
      ['guitar', 6],
      ['ukulele', 4],
      ['mandolin', 4],
      ['banjo', 5],
    ] as const) {
      await instrument.selectOption(preset)
      await expect(page.locator('.tuner-string')).toHaveCount(count)
    }
  })
})
