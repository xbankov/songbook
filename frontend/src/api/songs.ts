import {
  apiDelete,
  apiGet,
  apiGetWithHeaders,
  apiPost,
  apiPut,
  apiRequest,
  apiUpload,
  downloadFile,
} from './client'

export interface SongResponse {
  id: string
  title: string
  artist: string
  capo: number
  key: string | null
  body: string
  metadata: Record<string, unknown> & { audio_file?: string; youtube_url?: string }
  tags: string[]
  version: number
  created_at: string
  updated_at: string
}

export interface SongCreate {
  title: string
  artist?: string
  capo?: number
  key?: string
  body?: string
  tags?: string[]
  // The API reads song metadata under this key on create and update.
  metadata_?: Record<string, unknown>
}

export interface ListParams {
  search?: string
  artist?: string
  tag?: string
  difficulty?: string
  genre?: string
  letter?: string
  sort?: string
  order?: string
  limit?: number
  offset?: number
}

export interface SongListResponse {
  items: SongResponse[]
  total: number
}

export async function listSongs(params?: ListParams): Promise<SongListResponse> {
  const { data, headers } = await apiGetWithHeaders<SongResponse[]>(
    '/api/songs',
    params as Record<string, string | number | undefined>,
  )
  const total = Number(headers.get('X-Total-Count') ?? data.length)
  return { items: data, total }
}

export function getSong(id: string): Promise<SongResponse> {
  return apiGet(`/api/songs/${id}`)
}

export function createSong(data: SongCreate): Promise<SongResponse> {
  return apiPost('/api/songs', data)
}

export function updateSong(id: string, data: Partial<SongCreate>): Promise<SongResponse> {
  return apiPut(`/api/songs/${id}`, data)
}

export function deleteSong(id: string): Promise<void> {
  return apiDelete(`/api/songs/${id}`)
}

export function importSong(url: string): Promise<SongResponse> {
  return apiPost(`/api/songs/import?url=${encodeURIComponent(url)}`)
}

export function transposeSong(id: string, interval: number): Promise<SongResponse> {
  return apiGet(`/api/songs/${id}/transpose?interval=${interval}`)
}

export function bulkImport(text: string): Promise<SongResponse[]> {
  return apiPost('/api/songs/import/bulk', text, 'text/plain')
}

export interface BatchEntry {
  index: number
  filename: string
  title: string
  artist: string
  capo: number
  key: string | null
  duplicate: boolean
  error: string | null
}

export interface BatchImportResult {
  imported: SongResponse[]
  skipped: { index: number; reason: string }[]
}

function batchForm(files: File[]): FormData {
  const form = new FormData()
  files.forEach((file) => {
    form.append('files', file)
  })
  return form
}

/** Dry run: what each uploaded file (or zip member) would become. */
export function previewImportFiles(files: File[]): Promise<{ entries: BatchEntry[] }> {
  return apiUpload('/api/songs/import/files?dry_run=true', batchForm(files))
}

export function importFiles(files: File[], selected: number[]): Promise<BatchImportResult> {
  const query = selected.join(',')
  return apiUpload(`/api/songs/import/files?dry_run=false&selected=${query}`, batchForm(files))
}

export type TabImportStatus = 'new' | 'matched' | 'duplicate' | 'unreadable' | 'rejected'

export interface TabImportEntry {
  index: number
  filename: string
  title: string
  artist: string
  status: TabImportStatus
  /** The library song the file attaches to. */
  song_id: string | null
  /** The earlier row whose new song this file attaches to. */
  same_as: number | null
  error: string | null
}

export interface TabImportResult {
  imported: {
    index: number
    song_id: string
    title: string
    artist: string
    new_song: boolean
    /** True when the tab was added to a song already in the library. */
    existing_song: boolean
  }[]
  skipped: { index: number; reason: string }[]
}

/** Dry run: what each Guitar Pro file (or zip member) would become. */
export function previewGuitarProImport(files: File[]): Promise<{ entries: TabImportEntry[] }> {
  return apiUpload('/api/songs/import/guitar-pro?dry_run=true', batchForm(files))
}

export function importGuitarPro(files: File[], selected: number[]): Promise<TabImportResult> {
  return apiUpload(
    `/api/songs/import/guitar-pro?dry_run=false&selected=${selected.join(',')}`,
    batchForm(files),
  )
}

export interface KeyChord {
  name: string
  count: number
  in_key: boolean
}

export interface SongAnalysis {
  suggested_key: string | null
  confidence: number | null
  method: string | null
  key_type: 'major' | 'minor' | null
  chord_count: number
  key_chords: string[]
  chords: KeyChord[]
}

export interface SongVersion {
  id: string
  song_id: string
  version: number
  title: string
  artist: string
  capo: number
  key: string | null
  body: string
  author: string
  created_at: string
}

export function listVersions(id: string): Promise<SongVersion[]> {
  return apiGet(`/api/songs/${id}/versions`)
}

export function getVersion(id: string, version: number): Promise<SongVersion> {
  return apiGet(`/api/songs/${id}/versions/${version}`)
}

export function restoreVersion(id: string, version: number): Promise<SongResponse> {
  return apiPost(`/api/songs/${id}/versions/${version}/restore`)
}

export function favoriteVersion(id: string, version: number): Promise<SongResponse> {
  return apiPost(`/api/songs/${id}/versions/${version}/favorite`)
}

export function unfavoriteVersion(id: string, version: number): Promise<SongResponse> {
  return apiDelete(`/api/songs/${id}/versions/${version}/favorite`)
}

export function forkVersion(id: string, version: number): Promise<SongResponse> {
  return apiPost(`/api/songs/${id}/versions/${version}/fork`)
}

/** Set or clear (null) the song's YouTube link (#25); no new version. */
export function setYoutubeLink(id: string, url: string | null): Promise<SongResponse> {
  return apiPut(`/api/songs/${id}/youtube`, { url })
}

/**
 * Replace the song's listening links (Spotify, Apple Music, any page); an
 * empty list removes them. No new version is created.
 */
export function setListeningLinks(id: string, links: string[]): Promise<SongResponse> {
  return apiPut(`/api/songs/${id}/listening-links`, { links })
}

/** A catalog song offered or attached as a song's Spotify link. */
export interface SpotifyTrack {
  wikidata_id: string
  title: string
  artist: string | null
  spotify_track_id: string
}

export interface SpotifyLookup {
  song: SongResponse
  /** The track that was attached; null when nothing certain was found. */
  found: SpotifyTrack | null
  /** Up to three tracks to choose from when nothing was attached. */
  candidates: SpotifyTrack[]
}

/** Look up the song's Spotify track in the local catalog; attaches a certain match. */
export function findSpotifyLink(id: string): Promise<SpotifyLookup> {
  return apiPost(`/api/songs/${id}/spotify-link/find`)
}

/** Attach a track the user picked from a lookup's candidates. */
export function chooseSpotifyLink(id: string, wikidataId: string): Promise<SongResponse> {
  return apiPut(`/api/songs/${id}/spotify-link`, { wikidata_id: wikidataId })
}

export function analyzeSong(id: string): Promise<SongAnalysis> {
  return apiGet(`/api/songs/${id}/analyze`)
}

export interface SongTab {
  id: string
  song_id: string
  filename: string
  format: string
  size: number
  is_default: boolean
  created_at: string
}

export function listSongTabs(id: string): Promise<SongTab[]> {
  return apiGet(`/api/songs/${id}/tabs`)
}

export function uploadSongTab(id: string, file: File): Promise<SongTab> {
  const form = new FormData()
  form.append('file', file)
  return apiUpload(`/api/songs/${id}/tabs`, form)
}

export function setDefaultSongTab(id: string, tabId: string): Promise<SongTab> {
  return apiRequest(`/api/songs/${id}/tabs/${tabId}`, {
    method: 'PATCH',
    body: { is_default: true },
  })
}

export function deleteSongTab(id: string, tabId: string): Promise<void> {
  return apiDelete(`/api/songs/${id}/tabs/${tabId}`)
}

export function songTabFileUrl(id: string, tabId: string): string {
  return `/api/songs/${id}/tabs/${tabId}/file`
}

export function downloadSongTab(id: string, tabId: string, filename: string): Promise<void> {
  return downloadFile(songTabFileUrl(id, tabId), filename)
}

export interface SongSource {
  id: string
  song_id: string
  source_type: string
  source_url: string | null
  fetched_at: string
  parser_version: string | null
}

export function listSongSources(id: string): Promise<SongSource[]> {
  return apiGet(`/api/songs/${id}/sources`)
}
