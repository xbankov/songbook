// Catalog identifiers come from an imported file, so they are checked again
// here before they become links.

const SPOTIFY_TRACK_ID = /^[0-9A-Za-z]{22}$/
const YOUTUBE_VIDEO_ID = /^[0-9A-Za-z_-]{11}$/

export interface CatalogLink {
  label: string
  url: string
}

/** Listening links for a catalog song; ids that look wrong get no link. */
export function catalogLinks(song: {
  spotify_track_id: string | null
  youtube_video_id: string | null
}): CatalogLink[] {
  const links: CatalogLink[] = []
  if (song.spotify_track_id && SPOTIFY_TRACK_ID.test(song.spotify_track_id)) {
    links.push({
      label: 'Spotify',
      url: `https://open.spotify.com/track/${song.spotify_track_id}`,
    })
  }
  if (song.youtube_video_id && YOUTUBE_VIDEO_ID.test(song.youtube_video_id)) {
    links.push({
      label: 'YouTube',
      url: `https://www.youtube.com/watch?v=${song.youtube_video_id}`,
    })
  }
  return links
}
