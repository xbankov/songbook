import { describe, expect, it } from 'vitest'

import { readListeningLinks, toListeningLink } from './listeningLinks'

const TRACK = '4uLU6hMCjMI75M1A2tKUQC'

describe('toListeningLink', () => {
  it('builds a Spotify link with the track id for the embed', () => {
    expect(toListeningLink(`https://open.spotify.com/track/${TRACK}`)).toEqual({
      service: 'spotify',
      url: `https://open.spotify.com/track/${TRACK}`,
      label: 'Open in Spotify',
      spotifyTrackId: TRACK,
    })
  })

  it('names known services and falls back to the host name', () => {
    expect(toListeningLink('https://music.apple.com/us/album/x/1')?.label).toBe(
      'Open in Apple Music',
    )
    expect(toListeningLink('https://music.youtube.com/watch?v=a')?.service).toBe('youtube_music')
    expect(toListeningLink('https://www.bandcamp.com/track/x')).toEqual({
      service: 'link',
      url: 'https://www.bandcamp.com/track/x',
      label: 'Open bandcamp.com',
    })
  })

  it.each([
    'javascript:alert(1)',
    'data:text/html,hi',
    'not a url',
    'https://user:pw@example.org/',
    'https://open.spotify.com/album/1DFixLWuPkv3KT3TnV35m3',
    `https://open.spotify.com/track/${TRACK}/../../embed/x`,
  ])('refuses %s', (raw) => {
    expect(toListeningLink(raw)).toBeNull()
  })
})

describe('readListeningLinks', () => {
  it('keeps valid stored links in order and skips broken entries', () => {
    const links = readListeningLinks({
      listening_links: [
        { service: 'link', url: 'https://example.org/' },
        null,
        { service: 'spotify', url: 42 },
        { service: 'spotify', url: 'javascript:alert(1)' },
        { service: 'link', url: `https://open.spotify.com/track/${TRACK}` },
      ],
    })
    expect(links.map((link) => link.service)).toEqual(['link', 'spotify'])
  })

  it('keeps the catalog song a found link came from', () => {
    const url = `https://open.spotify.com/track/${TRACK}`
    const links = readListeningLinks({
      listening_links: [
        { service: 'spotify', url, found: { source: 'catalog', title: 'Hey', artist: 'Band' } },
        { service: 'spotify', url, found: { source: 'catalog', title: 'Hey', artist: 3 } },
        { service: 'spotify', url, found: { source: 'other', title: 'Hey' } },
        { service: 'spotify', url, found: 'catalog' },
      ],
    })
    expect(links.map((link) => link.found)).toEqual([
      { title: 'Hey', artist: 'Band' },
      { title: 'Hey', artist: null },
      undefined,
      undefined,
    ])
  })

  it('returns nothing for missing or malformed metadata', () => {
    expect(readListeningLinks(undefined)).toEqual([])
    expect(readListeningLinks({ listening_links: 'x' })).toEqual([])
  })
})
