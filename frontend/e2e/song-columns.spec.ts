import { expect, test, type Page } from '@playwright/test'

import { mockApi, settings, song } from './fixtures'

// #197: the song view must never overlap, clip, or scroll sideways, at any
// width, in either display mode, with any column choice.

const longSong = {
  ...song,
  body: [
    '{start_of_verse}',
    '[G]Down the road where the [C]river runs [G]slow',
    'I [Em]walked along the [D]water with my [G]banjo',
    '[G]Every mile a [C]memory of the [D]hills I [G]know',
    '{end_of_verse}',
    '',
    '{start_of_chorus}',
    '[C]Oh the mountain [G]calls me home',
    '[Em]Through the pines and the [D]rocky stone',
    '{end_of_chorus}',
    '',
    '{start_of_verse}',
    '[G]Mama sang the [C]old hymns by the [G]fire',
    '[Em]Daddy played the [D]fiddle late at [G]night',
    '{end_of_verse}',
  ].join('\n'),
}

// Lines stay under ~40 characters, so two columns fit a desktop window but a
// phone has to wrap them.
const WIDTHS = [320, 375, 390, 768, 1024, 1440]

async function openSong(
  page: Page,
  width: number,
  { layout, displayMode = 'above' }: { layout?: string; displayMode?: string } = {},
) {
  await mockApi(page)
  let current = { ...settings, display_mode: displayMode }
  await page.route('**/api/settings', async (route) => {
    if (route.request().method() === 'PUT') {
      current = { ...current, ...route.request().postDataJSON() }
    }
    await route.fulfill({ json: current })
  })
  await page.route(`**/api/songs/${song.id}`, (route) => route.fulfill({ json: longSong }))
  if (layout) {
    await page.addInitScript((value) => {
      if (!sessionStorage.getItem('e2e-layout-seeded')) {
        localStorage.setItem('songbook:column-layout', value)
        sessionStorage.setItem('e2e-layout-seeded', '1')
      }
    }, layout)
  }
  await page.setViewportSize({ width, height: 900 })
  await page.goto(`/songs/${song.id}`)
  await expect(page.locator('.song-title')).toHaveText(song.title)
}

function columnCount(page: Page) {
  return page.locator('.song-body').evaluate((el) => getComputedStyle(el).columnCount)
}

/**
 * No horizontal page scroll; no row wider than its box or the song body.
 * The song view measures again on the next animation frame after a size
 * change, so this polls until the layout settles instead of checking once.
 */
async function expectNoOverflow(page: Page, label: string) {
  await expect.poll(() => findOverflow(page), { message: label }).toEqual([])
}

function findOverflow(page: Page) {
  return page.evaluate(() => {
    const issues: string[] = []
    const root = document.documentElement
    if (root.scrollWidth !== root.clientWidth) {
      issues.push(`page scrolls: ${root.scrollWidth} > ${root.clientWidth}`)
    }
    const body = document.querySelector('.song-body')!.getBoundingClientRect()
    for (const el of document.querySelectorAll<HTMLElement>(
      '.chord-row, .lyric-row, .line-inline',
    )) {
      const box = el.getBoundingClientRect()
      if (el.scrollWidth > el.clientWidth + 1) {
        issues.push(`${el.className} overflows: "${el.textContent}"`)
      }
      if (box.right > body.right + 1 || box.left < body.left - 1) {
        issues.push(`${el.className} outside the song body: "${el.textContent}"`)
      }
    }
    return issues
  })
}

test.describe('Song view columns (#197)', () => {
  for (const width of WIDTHS) {
    test(`nothing overlaps or overflows at ${width}px`, async ({ page }) => {
      await openSong(page, width)
      for (const mode of ['Above', 'Inline']) {
        await page.getByRole('button', { name: mode, exact: true }).click()
        for (const layout of ['Auto', '1 col', '2 col']) {
          await page.getByRole('button', { name: layout, exact: true }).click()
          await expectNoOverflow(page, `${width}px ${mode} ${layout}`)
        }
      }
    })
  }

  test('phone: Auto uses one column, forced 2 col explains the fallback', async ({ page }) => {
    await openSong(page, 390)
    await expect(page.getByRole('button', { name: 'Auto', exact: true })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    expect(await columnCount(page)).not.toBe('2')
    await expect(page.locator('.columns-note')).toHaveCount(0)

    await page.getByRole('button', { name: '2 col', exact: true }).click()
    expect(await columnCount(page)).not.toBe('2')
    await expect(page.locator('.columns-note')).toContainText('Two columns do not fit')
  })

  test('desktop: 2 col and Auto use two columns; 1 col uses one', async ({ page }) => {
    await openSong(page, 1440, { layout: '2' })
    await expect.poll(() => columnCount(page)).toBe('2')
    await expect(page.locator('.columns-note')).toHaveCount(0)

    await page.getByRole('button', { name: 'Auto', exact: true }).click()
    await expect.poll(() => columnCount(page)).toBe('2')

    await page.getByRole('button', { name: '1 col', exact: true }).click()
    await expect.poll(() => columnCount(page)).not.toBe('2')
  })

  test('the choice is remembered per device and re-evaluated on resize', async ({ page }) => {
    await openSong(page, 1440)
    await page.getByRole('button', { name: '2 col', exact: true }).click()
    await expect.poll(() => columnCount(page)).toBe('2')

    // A narrower window falls back to one column without a reload.
    await page.setViewportSize({ width: 390, height: 900 })
    await expect.poll(() => columnCount(page)).not.toBe('2')
    await expect(page.locator('.columns-note')).toBeVisible()
    await expectNoOverflow(page, 'after resize')

    await page.reload()
    await expect(page.getByRole('button', { name: '2 col', exact: true })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    await page.setViewportSize({ width: 1440, height: 900 })
    await expect.poll(() => columnCount(page)).toBe('2')
    await expect(page.locator('.columns-note')).toHaveCount(0)
  })

  test('a wrapped line keeps each chord above its syllable', async ({ page }) => {
    await openSong(page, 320, { layout: '1' })
    const line = page.locator('.line-above').first()
    // The first line is wider than a phone, so it wraps into several rows.
    expect(await line.locator('.lyric-row').count()).toBeGreaterThan(1)
    await expect(line.locator('.chord-btn')).toHaveCount(3)
    expect((await line.locator('.lyric-row').allTextContents()).join(' ')).toBe(
      'Down the road where the river runs slow',
    )

    // "river" starts right under the C chord, in the same wrapped row.
    const rows = line.locator('.chord-row')
    const lyrics = line.locator('.lyric-row')
    const count = await rows.count()
    let found = false
    for (let i = 0; i < count; i++) {
      const chordText = (await rows.nth(i).textContent()) ?? ''
      const lyricText = (await lyrics.nth(i).textContent()) ?? ''
      const column = chordText.indexOf('C')
      if (column >= 0) {
        expect(lyricText.slice(column, column + 5)).toBe('river')
        found = true
      }
    }
    expect(found).toBe(true)
  })

  test('larger text in performance mode re-wraps without overflow', async ({ page }) => {
    await openSong(page, 390)
    await page.getByRole('button', { name: 'Performance' }).click()
    const larger = page.getByRole('button', { name: 'Larger text' })
    for (let i = 0; i < 6; i++) await larger.click()
    await expectNoOverflow(page, 'performance, larger text')
  })

  test('print keeps whole lines even when the screen wrapped them', async ({ page }) => {
    await openSong(page, 320, { layout: '1' })
    const line = page.locator('.line-above').first()
    expect(await line.locator('.lyric-row').count()).toBeGreaterThan(1)

    await page.emulateMedia({ media: 'print' })
    await expect(line.locator('.lyric-row')).toHaveCount(1)
    await expect(line.locator('.lyric-row')).toHaveText('Down the road where the river runs slow')

    await page.emulateMedia({ media: 'screen' })
    await expect.poll(() => line.locator('.lyric-row').count()).toBeGreaterThan(1)
  })
})
