import { apiGet, apiPost, apiPut, apiDelete, apiDownload, apiUpload } from './client'
import type { SongResponse } from './songs'

export interface SongbookMetadata {
  subtitle: string | null
  author: string | null
  date: string | null
  genre: string | null
  difficulty: string | null
}

/**
 * A songbook's own print layout. A missing value follows the global settings
 * or the built-in layout.
 */
export interface SongbookPrintSettings {
  paper_size?: 'A4' | 'A5' | 'Letter'
  orientation?: 'portrait' | 'landscape'
  margin_mm?: number
  font_size?: number
  chord_weight?: 'normal' | 'bold'
  /** `#rrggbb` */
  chord_color?: string
  page_numbers?: boolean
  cover_page?: boolean
  table_of_contents?: boolean
  page_breaks?: 'new_page' | 'keep_together'
  section_labels?: 'underlined' | 'plain' | 'hidden'
  /** Column layout a song starts with when it is added to the songbook. */
  default_columns?: 1 | 2
  /** Two A5 pages per side of an A4 sheet, in booklet order. Needs A5 portrait. */
  booklet?: boolean
  /** Songs longer than one page start on a left page, adding a blank page when needed. */
  long_songs_start_left?: boolean
}

export interface SongbookPrintPreset {
  id: string
  name: string
  settings: SongbookPrintSettings
}

export interface SongbookResponse extends SongbookMetadata {
  id: string
  name: string
  description: string | null
  print_settings: SongbookPrintSettings
  has_cover_image: boolean
  created_at: string
  updated_at: string
}

export interface SongbookEntryResponse {
  id: string
  song_id: string
  songbook_id: string
  sort_order: number
  transpose: number
  double_column: number
  /** Capo for this songbook only; null follows the song's capo. */
  capo: number | null
  song: SongResponse | null
}

export interface SongbookDetailResponse extends SongbookResponse {
  entries: SongbookEntryResponse[]
}

export interface SongbookCreate {
  name: string
  description?: string
}

export function listSongbooks(): Promise<SongbookResponse[]> {
  return apiGet('/api/songbooks')
}

export function getSongbook(id: string): Promise<SongbookDetailResponse> {
  return apiGet(`/api/songbooks/${id}`)
}

export function createSongbook(data: SongbookCreate): Promise<SongbookResponse> {
  return apiPost('/api/songbooks', data)
}

export type SongbookUpdate = Partial<SongbookMetadata> & {
  name?: string
  description?: string
  /** Replaces all stored print settings. */
  print_settings?: SongbookPrintSettings | null
}

export function listPrintPresets(): Promise<SongbookPrintPreset[]> {
  return apiGet('/api/songbooks/print-presets')
}

export function updateSongbook(id: string, data: SongbookUpdate): Promise<SongbookResponse> {
  return apiPut(`/api/songbooks/${id}`, data)
}

export function deleteSongbook(id: string): Promise<void> {
  return apiDelete(`/api/songbooks/${id}`)
}

export function getCoverImage(id: string): Promise<Blob> {
  return apiDownload(`/api/songbooks/${id}/cover-image`)
}

export function uploadCoverImage(id: string, file: File): Promise<SongbookResponse> {
  const formData = new FormData()
  formData.append('file', file)
  return apiUpload(`/api/songbooks/${id}/cover-image`, formData)
}

export function deleteCoverImage(id: string): Promise<SongbookResponse> {
  return apiDelete(`/api/songbooks/${id}/cover-image`)
}

export function addSongToSongbook(
  songbookId: string,
  songId: string,
): Promise<SongbookEntryResponse> {
  return apiPost(`/api/songbooks/${songbookId}/songs?song_id=${songId}`)
}

export interface SongbookEntryUpdate {
  sort_order?: number
  transpose?: number
  double_column?: number
  capo?: number | null
}

export function updateSongbookEntry(
  songbookId: string,
  entryId: string,
  data: SongbookEntryUpdate,
): Promise<SongbookEntryResponse> {
  return apiPut(`/api/songbooks/${songbookId}/songs/${entryId}`, data)
}

export function reorderSongbook(
  songbookId: string,
  entryIds: string[],
): Promise<SongbookDetailResponse> {
  return apiPut(`/api/songbooks/${songbookId}/order`, { entry_ids: entryIds })
}

export function removeSongFromSongbook(songbookId: string, entryId: string): Promise<void> {
  return apiDelete(`/api/songbooks/${songbookId}/songs/${entryId}`)
}
