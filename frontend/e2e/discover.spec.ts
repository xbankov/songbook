import { expect, test, type Page } from '@playwright/test'

import { mockApi, song } from './fixtures'

const genres = [
  { name: 'rock', song_count: 2 },
  { name: 'folk', song_count: 1 },
]

function catalogSong(overrides: Record<string, unknown>) {
  return {
    wikidata_id: 'Q1',
    title: 'Untitled',
    artist: null,
    release_year: null,
    genres: [],
    spotify_track_id: null,
    youtube_video_id: null,
    isrc: null,
    musicbrainz_recording_id: null,
    popularity: null,
    library_song_id: null,
    ...overrides,
  }
}

const rockSong = catalogSong({
  wikidata_id: 'Q100',
  title: 'Loud Song',
  artist: 'The Amps',
  release_year: 1971,
  genres: ['rock'],
  spotify_track_id: '4uLU6hMCjMI75M1A2tKUQC',
  youtube_video_id: 'dQw4w9WgXcQ',
  popularity: 90,
})
const ownedSong = catalogSong({
  wikidata_id: 'Q200',
  title: song.title,
  artist: song.artist,
  genres: ['rock'],
  popularity: 80,
  library_song_id: song.id,
})
const folkSong = catalogSong({
  wikidata_id: 'Q300',
  title: 'Quiet Song',
  artist: 'Fiddler',
  genres: ['folk'],
  popularity: 70,
})

/** Mock the catalog routes and record every API request the page makes. */
async function mockCatalog(
  page: Page,
  {
    catalogGenres = genres,
    addStatus = 201,
    failGenre,
  }: { catalogGenres?: typeof genres; addStatus?: number; failGenre?: string } = {},
) {
  const requests: string[] = []
  let added = false
  page.on('request', (request) => {
    const url = new URL(request.url())
    if (url.pathname.startsWith('/api/')) requests.push(`${request.method()} ${url.pathname}`)
  })
  await page.route('**/api/catalog/genres', (route) => route.fulfill({ json: catalogGenres }))
  await page.route(
    (url) => url.pathname === '/api/catalog/songs',
    (route) => {
      const genre = new URL(route.request().url()).searchParams.get('genre')
      if (!catalogGenres.length) return route.fulfill({ json: [] })
      if (failGenre && genre === failGenre) {
        return route.fulfill({ status: 500, json: { detail: 'The catalog is not readable.' } })
      }
      if (genre === 'folk') return route.fulfill({ json: [folkSong] })
      const loud = added
        ? { ...rockSong, library_song_id: 'eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee' }
        : rockSong
      return route.fulfill({ json: [loud, ownedSong] })
    },
  )
  await page.route('**/api/catalog/songs/*/library', (route) => {
    // After any add, even a 409, the song is in the library, so lists show it there.
    added = true
    if (addStatus !== 201) {
      return route.fulfill({
        status: addStatus,
        json: { detail: `"${rockSong.title}" is already in your library.` },
      })
    }
    return route.fulfill({
      status: 201,
      json: { ...song, id: '99999999-9999-9999-9999-999999999999', title: rockSong.title },
    })
  })
  return requests
}

test.describe('Discover', () => {
  test('lists the top songs of a genre and marks the ones in the library', async ({ page }) => {
    await mockApi(page)
    await mockCatalog(page)

    await page.goto('/songs')
    await page.getByRole('link', { name: 'Discover' }).click()

    const rows = page.locator('.discover-table tbody tr')
    await expect(rows).toHaveCount(2)
    const loud = rows.filter({ hasText: 'Loud Song' })
    await expect(loud).toContainText('The Amps')
    await expect(loud).toContainText('1971')
    await expect(loud.getByRole('link', { name: 'Spotify' })).toHaveAttribute(
      'href',
      'https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC',
    )
    await expect(loud.getByRole('link', { name: 'YouTube' })).toHaveAttribute(
      'href',
      'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
    )
    const owned = rows.filter({ hasText: song.title })
    await expect(owned.getByRole('link', { name: 'In library' })).toHaveAttribute(
      'href',
      `/songs/${song.id}`,
    )
    await expect(owned.getByRole('button')).toHaveCount(0)

    await page.getByLabel('Genre').selectOption('folk')
    await expect(page).toHaveURL(/\/discover\?genre=folk$/)
    await expect(rows).toHaveCount(1)
    await expect(rows.first()).toContainText('Quiet Song')
    await expect(rows.first().getByRole('link', { name: /Spotify|YouTube/ })).toHaveCount(0)
  })

  test('adds a song to the library without fetching chords', async ({ page }) => {
    await mockApi(page)
    const requests = await mockCatalog(page)

    await page.goto('/discover')
    const loud = page.locator('.discover-table tbody tr', { hasText: 'Loud Song' })
    await loud.getByRole('button', { name: 'Add Loud Song to my list' }).click()

    await expect(loud.getByRole('link', { name: 'In library' })).toHaveAttribute(
      'href',
      '/songs/99999999-9999-9999-9999-999999999999',
    )
    await expect(page.getByText('Added "Loud Song" to your library, without chords.')).toBeVisible()
    const writes = requests.filter((r) => !r.startsWith('GET '))
    expect(writes).toEqual(['POST /api/catalog/songs/Q100/library'])
    expect(requests.filter((r) => /import|search|sources/.test(r))).toEqual([])
  })

  test('shows why a song could not be added', async ({ page }) => {
    await mockApi(page)
    const requests = await mockCatalog(page, { addStatus: 409 })

    await page.goto('/discover')
    const loud = page.locator('.discover-table tbody tr', { hasText: 'Loud Song' })
    await loud.getByRole('button', { name: 'Add Loud Song to my list' }).click()

    await expect(page.getByText('"Loud Song" is already in your library.')).toBeVisible()
    await expect(loud.getByRole('link', { name: 'In library' })).toHaveAttribute(
      'href',
      '/songs/eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee',
    )
    await expect(page.locator('.discover-table tbody tr')).toHaveCount(2)
    expect(requests.filter((r) => r === 'GET /api/catalog/songs')).toHaveLength(2)
  })

  test('does not keep the old genre songs when a genre fails to load', async ({ page }) => {
    await mockApi(page)
    await mockCatalog(page, { failGenre: 'folk' })

    await page.goto('/discover')
    await expect(page.locator('.discover-table tbody tr')).toHaveCount(2)
    await page.getByLabel('Genre').selectOption('folk')

    await expect(page.getByText('The catalog is not readable.')).toBeVisible()
    await expect(page.locator('.discover-table')).toHaveCount(0)
    await expect(page.getByText('No catalog songs in this genre.')).toHaveCount(0)
  })

  test('explains how to import an empty catalog', async ({ page }) => {
    await mockApi(page)
    await mockCatalog(page, { catalogGenres: [] })

    await page.goto('/discover')

    await expect(
      page.getByRole('heading', { name: 'The song catalog is not imported yet' }),
    ).toBeVisible()
    await expect(page.getByText('python -m app.catalog import')).toBeVisible()
    await expect(page.locator('.discover-table')).toHaveCount(0)
    await expect(page.getByLabel('Genre')).toHaveCount(0)
  })
})
