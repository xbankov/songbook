import { apiGet, apiRequest } from './client'
import type { SongResponse } from './songs'

export interface CatalogGenre {
  name: string
  song_count: number
}

export interface DiscoverSong {
  wikidata_id: string
  title: string
  artist: string | null
  release_year: number | null
  genres: string[]
  spotify_track_id: string | null
  youtube_video_id: string | null
  popularity: number | null
  /** The library song with the same title and artist, when there is one. */
  library_song_id: string | null
}

export function listCatalogGenres(): Promise<CatalogGenre[]> {
  return apiGet('/api/catalog/genres')
}

/** The best known catalog songs, of one genre when given. */
export function listTopCatalogSongs(genre?: string): Promise<DiscoverSong[]> {
  return apiGet('/api/catalog/songs', { genre })
}

/** Add a catalog song to the library as a song without chords. */
export function addCatalogSongToLibrary(wikidataId: string): Promise<SongResponse> {
  return apiRequest(`/api/catalog/songs/${encodeURIComponent(wikidataId)}/library`, {
    method: 'POST',
  })
}
