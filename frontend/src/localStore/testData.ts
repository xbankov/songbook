import type { GlobalSettings } from '../api/settings'
import type { SongResponse } from '../api/songs'
import type { SyncSongbook } from '../api/sync'

export function song(id: string, title = `Song ${id}`): SongResponse {
  return {
    id,
    title,
    artist: 'Artist',
    capo: 0,
    key: null,
    body: '[C]La la',
    metadata: {},
    tags: ['folk'],
    version: 1,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  }
}

export function songbook(id: string, songIds: string[] = []): SyncSongbook {
  return {
    id,
    name: `Book ${id}`,
    description: null,
    subtitle: null,
    author: null,
    date: null,
    genre: null,
    difficulty: null,
    print_settings: {},
    has_cover_image: false,
    chord_diagrams: 'none',
    entries: songIds.map((songId, index) => ({
      id: `${id}-entry-${index}`,
      song_id: songId,
      transpose: 0,
      double_column: 0,
      capo: null,
    })),
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  }
}

export function settings(): GlobalSettings {
  return {
    id: 'settings',
    transpose: 0,
    double_column: false,
    font: 'DejaVu Sans Mono',
    font_size: 9,
    display_mode: 'above',
    find_spotify_links: true,
  }
}
