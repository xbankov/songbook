import { downloadFile } from '../api/client'
import type { SongResponse } from '../api/songs'
import { confirmAction } from '../composables/useConfirmDialog'

/** Ask before deleting a song. True once it is deleted. */
export function confirmDeleteSong(
  song: Pick<SongResponse, 'id' | 'title' | 'version'>,
  deleteSong: (id: string) => Promise<void>,
): Promise<boolean> {
  const versions = song.version > 1 ? `all ${song.version} versions` : 'its history'
  return confirmAction({
    title: `Delete “${song.title}”?`,
    message: `This removes the song with ${versions} and any recording, scores and tabs. This cannot be undone.`,
    confirmLabel: 'Delete',
    danger: true,
    action: () => deleteSong(song.id),
    extra: {
      label: 'Export a ChordPro copy first',
      run: () => downloadFile(`/api/songs/${song.id}/export?format=chordpro`, `${song.title}.cho`),
    },
  })
}
