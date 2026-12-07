import { expect, test } from '@playwright/test'

import { mockApi } from './fixtures'

test.describe('Score and tab player', () => {
  test('opens the tab player from the tools page', async ({ page }) => {
    await mockApi(page)
    await page.goto('/tools')

    await page.getByRole('link', { name: 'Open score and tab player' }).click()

    await expect(page).toHaveURL(/\/tools\/tab-player$/)
    await expect(page.getByRole('heading', { name: 'Score and tab player' })).toBeVisible()
  })

  test('renders a local tab and prepares playback', async ({ page }) => {
    await mockApi(page)
    await page.goto('/tools/tab-player')

    await expect(page.getByRole('heading', { name: 'Score and tab player' })).toBeVisible()
    await page.getByLabel('Score or tab file').setInputFiles('e2e/fixtures/open-string-study.gp')

    await expect(page.getByText('open-string-study.gp')).toBeVisible()
    await expect(page.locator('.at-surface')).toBeVisible({ timeout: 20_000 })
    await expect(page.locator('.score-meta strong')).toHaveText('Open String Study')
    await expect(page.getByRole('button', { name: 'Play' })).toBeEnabled({ timeout: 20_000 })
  })

  test('renders a local MusicXML score', async ({ page }) => {
    await mockApi(page)
    await page.goto('/tools/tab-player')

    await page
      .getByLabel('Score or tab file')
      .setInputFiles('e2e/fixtures/musicxml-study.musicxml')

    await expect(page.locator('.at-surface')).toBeVisible({ timeout: 20_000 })
    await expect(page.locator('.score-meta strong')).toHaveText('MusicXML Study')
    await expect(page.getByRole('button', { name: 'Play' })).toBeEnabled({ timeout: 20_000 })
  })

  test('renders a compressed MusicXML score', async ({ page }) => {
    await mockApi(page)
    await page.goto('/tools/tab-player')

    await page.getByLabel('Score or tab file').setInputFiles('e2e/fixtures/musicxml-study.mxl')

    await expect(page.locator('.at-surface')).toBeVisible({ timeout: 20_000 })
    await expect(page.locator('.score-meta strong')).toHaveText('MusicXML Study')
    await expect(page.getByRole('button', { name: 'Play' })).toBeEnabled({ timeout: 20_000 })
  })

  test('reports an .xml file that is not MusicXML', async ({ page }) => {
    await mockApi(page)
    await page.goto('/tools/tab-player')
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible()

    await page.getByLabel('Score or tab file').setInputFiles('e2e/fixtures/not-musicxml.xml')

    // The load call and alphaTab's error event can both report the failure;
    // whichever runs last sets the message.
    await expect(page.getByRole('alert')).toContainText(
      /could not be read as a score or tab|could not load that/i,
    )
    await expect(page.getByRole('button', { name: 'Play' })).toHaveCount(0)
  })

  test('switches tracks and seeks', async ({ page }) => {
    await mockApi(page)
    await page.goto('/tools/tab-player')
    await page.getByLabel('Score or tab file').setInputFiles('e2e/fixtures/two-track-study.gp')
    await expect(page.getByRole('button', { name: 'Play' })).toBeEnabled({
      timeout: 20_000,
    })

    const track = page.getByLabel('Track', { exact: true })
    await expect(track).toHaveValue('0')
    await track.selectOption('1')

    await expect(page.locator('.score-meta')).toContainText('Bass (track 2 of 2)')
    const settings = page.locator('.playback-settings')
    await expect(settings).toHaveAttribute('data-track', '1')

    await page.getByLabel('Seek').fill('1000')
    await expect(page.getByLabel('Seek')).toHaveValue('1000')
    await expect(settings).toHaveAttribute('data-position', '1000')
  })

  test('mutes and solos tracks', async ({ page }) => {
    await mockApi(page)
    await page.goto('/tools/tab-player')
    await page.getByLabel('Score or tab file').setInputFiles('e2e/fixtures/two-track-study.gp')
    await expect(page.getByRole('button', { name: 'Play' })).toBeEnabled({
      timeout: 20_000,
    })

    await expect(page.locator('.score-meta strong')).toHaveText('Two Track Study', {
      timeout: 20_000,
    })
    const mixer = page.getByRole('group', { name: 'Track mixer' })
    await expect(mixer).toBeVisible()

    const muteGuitar = page.getByRole('button', { name: 'Mute Guitar' })
    await muteGuitar.click()
    await expect(muteGuitar).toHaveAttribute('aria-pressed', 'true')
    await expect(mixer).toHaveAttribute('data-mute-calls', '1')
    await expect(mixer).toHaveAttribute('data-mutes', '0')
    await expect(mixer).toHaveAttribute('data-last-mute', '0:true')

    const soloBass = page.getByRole('button', { name: 'Solo Bass' })
    await soloBass.click()
    await expect(soloBass).toHaveAttribute('aria-pressed', 'true')
    await expect(mixer).toHaveAttribute('data-solo-calls', '1')
    await expect(mixer).toHaveAttribute('data-solos', '1')
    await expect(mixer).toHaveAttribute('data-last-solo', '1:true')
  })

  test('changes playback speed, volume and looping', async ({ page }) => {
    await mockApi(page)
    await page.goto('/tools/tab-player')
    await page.getByLabel('Score or tab file').setInputFiles('e2e/fixtures/open-string-study.gp')
    await expect(page.getByRole('button', { name: 'Play' })).toBeEnabled({
      timeout: 20_000,
    })

    const settings = page.locator('.playback-settings')
    await page.getByLabel('Playback speed').fill('1.25')
    await expect(page.getByText('125%')).toBeVisible()
    await expect(settings).toHaveAttribute('data-speed', '1.25')

    await page.getByLabel('Master volume').fill('0.5')
    await expect(page.getByText('50%')).toBeVisible()
    await expect(settings).toHaveAttribute('data-volume', '0.50')

    const loop = page.getByLabel('Loop')
    await expect(loop).not.toBeChecked()
    await loop.check()
    await expect(loop).toBeChecked()
    await expect(settings).toHaveAttribute('data-loop', 'true')
  })

  test('rejects a file that is not a score or tab', async ({ page }) => {
    await mockApi(page)
    await page.goto('/tools/tab-player')

    await page.getByLabel('Score or tab file').setInputFiles('e2e/fixtures/not-a-tab.txt')

    await expect(page.getByRole('alert')).toContainText('Choose a Guitar Pro or MusicXML file')
    await expect(page.getByRole('button', { name: 'Play' })).toHaveCount(0)
  })
})
