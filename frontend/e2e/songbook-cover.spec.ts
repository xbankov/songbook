import { expect, test, type Page } from '@playwright/test'

import { mockApi, songbook } from './fixtures'

const coverFile = 'e2e/fixtures/cover.png'
const coverPath = `**/api/songbooks/${songbook.id}/cover-image`

/** Mock the cover image API; returns the methods of the requests seen. */
async function mockCover(page: Page, { stored }: { stored: boolean }): Promise<string[]> {
  await mockApi(page)
  await page.route(`**/api/songbooks/${songbook.id}`, (route) =>
    route.fulfill({ json: { ...songbook, has_cover_image: stored } }),
  )
  const methods: string[] = []
  await page.route(coverPath, (route) => {
    const method = route.request().method()
    methods.push(method)
    if (method === 'GET') return route.fulfill({ path: coverFile })
    return route.fulfill({ json: { ...songbook, has_cover_image: method === 'POST' } })
  })
  return methods
}

async function openCoverSection(page: Page) {
  await page.goto(`/songbooks/${songbook.id}`)
  await page.getByRole('button', { name: 'Edit' }).click()
  const section = page.getByRole('region', { name: 'Cover image' })
  await expect(section).toBeVisible()
  return section
}

/** Hold each upload until the returned function refuses it. */
async function holdUploads(page: Page): Promise<() => void> {
  let refuse = () => {}
  const refused = new Promise<void>((resolve) => (refuse = resolve))
  await page.route(coverPath, async (route) => {
    if (route.request().method() !== 'POST') return route.fallback()
    await refused
    return route.fulfill({ status: 400, json: { detail: 'That image is damaged.' } })
  })
  return refuse
}

test.describe('songbook cover image', () => {
  test('adds an image and shows it', async ({ page }) => {
    const methods = await mockCover(page, { stored: false })
    const section = await openCoverSection(page)
    await expect(section.getByText('Add image')).toBeVisible()
    await expect(section.getByRole('img')).toHaveCount(0)

    const upload = page.waitForRequest((req) => req.method() === 'POST')
    await section.getByLabel('Choose cover image').setInputFiles(coverFile)
    expect((await upload).headers()['content-type']).toContain('multipart/form-data')

    await expect(section.getByRole('img', { name: 'Cover image' })).toBeVisible()
    await expect(section.getByText('Replace image')).toBeVisible()
    expect(methods).toEqual(['POST'])
  })

  test('shows the stored image and removes it', async ({ page }) => {
    const methods = await mockCover(page, { stored: true })
    const section = await openCoverSection(page)
    await expect(section.getByRole('img', { name: 'Cover image' })).toBeVisible()

    await section.getByRole('button', { name: 'Remove image' }).click()
    await page.getByRole('dialog').getByRole('button', { name: 'Remove' }).click()

    await expect(section.getByText('Add image')).toBeVisible()
    await expect(section.getByRole('img')).toHaveCount(0)
    await expect(section.getByRole('button', { name: 'Remove image' })).toHaveCount(0)
    expect(methods).toEqual(['GET', 'DELETE'])
  })

  test('refuses other file types without uploading', async ({ page }) => {
    const methods = await mockCover(page, { stored: false })
    const section = await openCoverSection(page)

    await section.getByLabel('Choose cover image').setInputFiles('e2e/fixtures/not-a-tab.txt')

    await expect(section.getByText('Choose a JPEG, PNG or WebP image.')).toBeVisible()
    expect(methods).toEqual([])
  })

  test('keeps the stored image when the server refuses a new one', async ({ page }) => {
    await mockCover(page, { stored: true })
    await page.route(coverPath, (route) =>
      route.request().method() === 'POST'
        ? route.fulfill({ status: 400, json: { detail: 'That image is damaged.' } })
        : route.fallback(),
    )
    const section = await openCoverSection(page)
    const image = section.getByRole('img', { name: 'Cover image' })
    await expect(image).toBeVisible()
    const shown = await image.getAttribute('src')

    await section.getByLabel('Choose cover image').setInputFiles(coverFile)

    await expect(section.getByText('That image is damaged.')).toBeVisible()
    await expect(image).toHaveAttribute('src', shown ?? '')
  })

  test('keeps the edit form open until an upload ends', async ({ page }) => {
    await mockCover(page, { stored: false })
    const refuseUpload = await holdUploads(page)
    const section = await openCoverSection(page)
    const save = page.getByRole('button', { name: 'Save', exact: true })
    const cancel = page.getByRole('button', { name: 'Cancel', exact: true })

    await section.getByLabel('Choose cover image').setInputFiles(coverFile)
    await expect(save).toBeDisabled()
    await expect(cancel).toBeDisabled()

    refuseUpload()
    await expect(section.getByText('That image is damaged.')).toBeVisible()
    await expect(save).toBeEnabled()
    await cancel.click()
    await expect(section).toHaveCount(0)
  })

  test('dims the cover buttons until an upload ends', async ({ page }) => {
    await mockCover(page, { stored: true })
    const refuseUpload = await holdUploads(page)
    const section = await openCoverSection(page)
    const choose = section.locator('label')
    const remove = section.getByRole('button', { name: 'Remove image' })

    await section.getByLabel('Choose cover image').setInputFiles(coverFile)
    await expect(remove).toBeDisabled()
    for (const button of [choose, remove]) {
      await expect(button).toHaveCSS('opacity', '0.5')
      await expect(button).toHaveCSS('cursor', 'not-allowed')
    }

    refuseUpload()
    await expect(remove).toBeEnabled()
    for (const button of [choose, remove]) {
      await expect(button).toHaveCSS('opacity', '1')
      await expect(button).toHaveCSS('cursor', 'pointer')
    }
  })

  test('shows an upload error when a save ends during the upload', async ({ page }) => {
    await mockCover(page, { stored: false })
    const refuseUpload = await holdUploads(page)
    let finishSave = () => {}
    const saveFinished = new Promise<void>((resolve) => (finishSave = resolve))
    await page.route(`**/api/songbooks/${songbook.id}`, async (route) => {
      if (route.request().method() !== 'PUT') return route.fallback()
      await saveFinished
      return route.fulfill({ json: { ...songbook, name: 'Renamed' } })
    })
    const section = await openCoverSection(page)

    await page.getByPlaceholder('Songbook name').fill('Renamed')
    await page.getByRole('button', { name: 'Save', exact: true }).click()
    await section.getByLabel('Choose cover image').setInputFiles(coverFile)
    await expect(section.getByText('Saving…')).toBeVisible()
    finishSave()
    await expect(page.getByRole('heading', { name: 'Renamed' })).toBeVisible()

    refuseUpload()
    await expect(section.getByText('That image is damaged.')).toBeVisible()
  })
})
