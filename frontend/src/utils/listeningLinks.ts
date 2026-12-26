// Song metadata can be edited freely through the song API, so the stored
// listening links are re-checked here before they become links or an embed.

export type ListeningService = 'spotify' | 'apple_music' | 'youtube_music' | 'link'

export interface ListeningLink {
  service: ListeningService
  url: string
  /** Button text, e.g. "Open in Spotify". */
  label: string
  /** Set only for a Spotify track; the embed is built from it. */
  spotifyTrackId?: string
  /** Set when a catalog lookup found the link: the catalog song it came from. */
  found?: { title: string; artist: string | null }
}

const SPOTIFY_TRACK_PATH = /^\/track\/([A-Za-z0-9]{22})$/
const SERVICES: Partial<Record<string, { service: ListeningService; name: string }>> = {
  'music.apple.com': { service: 'apple_music', name: 'Apple Music' },
  'music.youtube.com': { service: 'youtube_music', name: 'YouTube Music' },
}

export function toListeningLink(raw: string): ListeningLink | null {
  let parsed: URL
  try {
    parsed = new URL(raw)
  } catch {
    // Not a URL at all: there is nothing safe to show for it.
    return null
  }
  if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') return null
  if (parsed.username || parsed.password) return null
  const host = parsed.hostname.toLowerCase().replace(/^www\./, '')
  if (host === 'open.spotify.com') {
    const match = SPOTIFY_TRACK_PATH.exec(parsed.pathname)
    if (!match) return null
    return {
      service: 'spotify',
      url: `https://open.spotify.com/track/${match[1]}`,
      label: 'Open in Spotify',
      spotifyTrackId: match[1],
    }
  }
  const known = SERVICES[host]
  if (known) return { service: known.service, url: parsed.href, label: `Open in ${known.name}` }
  return { service: 'link', url: parsed.href, label: `Open ${host}` }
}

/** The usable links stored in a song's metadata, in their saved order. */
export function readListeningLinks(metadata: Record<string, unknown> | undefined): ListeningLink[] {
  const stored = metadata?.listening_links
  if (!Array.isArray(stored)) return []
  const links: ListeningLink[] = []
  for (const item of stored) {
    const url = (item as { url?: unknown } | null)?.url
    if (typeof url !== 'string') continue
    const link = toListeningLink(url)
    if (!link) continue
    const found = readFound((item as { found?: unknown }).found)
    links.push(found ? { ...link, found } : link)
  }
  return links
}

function readFound(raw: unknown): ListeningLink['found'] {
  if (typeof raw !== 'object' || raw === null) return undefined
  const { source, title, artist } = raw as Record<string, unknown>
  if (source !== 'catalog' || typeof title !== 'string') return undefined
  return { title, artist: typeof artist === 'string' ? artist : null }
}
