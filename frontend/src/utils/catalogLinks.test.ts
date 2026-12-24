import { describe, expect, it } from 'vitest'

import { catalogLinks } from './catalogLinks'

const TRACK = '4uLU6hMCjMI75M1A2tKUQC'
const VIDEO = 'dQw4w9WgXcQ'

describe('catalogLinks', () => {
  it('builds Spotify and YouTube links from the ids', () => {
    expect(catalogLinks({ spotify_track_id: TRACK, youtube_video_id: VIDEO })).toEqual([
      { label: 'Spotify', url: `https://open.spotify.com/track/${TRACK}` },
      { label: 'YouTube', url: `https://www.youtube.com/watch?v=${VIDEO}` },
    ])
  })

  it('returns no links when the ids are unknown', () => {
    expect(catalogLinks({ spotify_track_id: null, youtube_video_id: null })).toEqual([])
  })

  it.each([
    ['../../evil', null],
    [`${TRACK}x`, null],
    [null, 'abc"><script>'],
    [null, `${VIDEO}&x=1`],
  ])('drops ids that do not have the expected form (%s, %s)', (spotify, youtube) => {
    expect(catalogLinks({ spotify_track_id: spotify, youtube_video_id: youtube })).toEqual([])
  })
})
