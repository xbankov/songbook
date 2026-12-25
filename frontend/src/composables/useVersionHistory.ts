import { computed, ref } from 'vue'
import {
  favoriteVersion,
  forkVersion,
  listVersions,
  restoreVersion,
  unfavoriteVersion,
  type SongResponse,
  type SongVersion,
} from '../api/songs'
import { useSongStore } from '../stores/songs'
import { confirmAction } from './useConfirmDialog'

function errorMessage(e: unknown, fallback: string): string {
  return e instanceof Error ? e.message : fallback
}

export interface VersionHistoryOptions {
  // Runs after a restore replaced the current song, before the list reloads.
  onRestored: () => Promise<void>
  // Shows a song created by forking a version.
  openForked: (song: SongResponse) => void
}

// The version history panel of the song page: listing, favourites,
// permalinks, forks and restores of the current song's versions.
export function useVersionHistory(
  songId: () => string,
  { onRestored, openForked }: VersionHistoryOptions,
) {
  const store = useSongStore()
  const versions = ref<SongVersion[]>([])
  const open = ref(false)
  const loading = ref(false)
  const restoring = ref<number | null>(null)
  const error = ref('')
  const notice = ref('')

  const favorites = computed<number[]>(() => {
    const value = store.current?.metadata?.favorite_versions
    return Array.isArray(value)
      ? value.filter((item): item is number => typeof item === 'number')
      : []
  })

  function isFavorite(version: number): boolean {
    return favorites.value.includes(version)
  }

  // Called when another song loads into the page.
  function reset() {
    versions.value = []
    open.value = false
  }

  async function toggle() {
    open.value = !open.value
    // The list stays cached while the same song is shown.
    if (!open.value || versions.value.length) return
    loading.value = true
    error.value = ''
    try {
      versions.value = await listVersions(songId())
    } catch (e: unknown) {
      error.value = errorMessage(e, 'Could not load versions')
    } finally {
      loading.value = false
    }
  }

  async function toggleFavorite(version: SongVersion) {
    error.value = ''
    notice.value = ''
    const id = songId()
    try {
      store.current = isFavorite(version.version)
        ? await unfavoriteVersion(id, version.version)
        : await favoriteVersion(id, version.version)
    } catch (e: unknown) {
      error.value = errorMessage(e, 'Could not update favourite')
    }
  }

  async function copyLink(version: SongVersion) {
    const url = `${window.location.origin}/songs/${songId()}/print?version=${version.version}`
    try {
      await navigator.clipboard.writeText(url)
      error.value = ''
      notice.value = `Link to v${version.version} copied`
    } catch {
      // Clipboard access needs permission and a secure page.
      error.value = 'Could not copy the link'
    }
  }

  async function fork(version: SongVersion) {
    const confirmed = await confirmAction({
      title: `Fork version ${version.version} into a new song?`,
      message: 'This song stays as it is.',
      confirmLabel: 'Fork',
    })
    if (!confirmed) return
    error.value = ''
    notice.value = ''
    try {
      openForked(await forkVersion(songId(), version.version))
    } catch (e: unknown) {
      error.value = errorMessage(e, 'Fork failed')
    }
  }

  async function restore(version: SongVersion) {
    const confirmed = await confirmAction({
      title: `Restore version ${version.version}?`,
      message: 'This creates a new version, so the current one is kept in the history.',
      confirmLabel: 'Restore',
    })
    if (!confirmed) return
    const id = songId()
    restoring.value = version.version
    error.value = ''

    let restored: SongResponse
    try {
      restored = await restoreVersion(id, version.version)
    } catch (e: unknown) {
      error.value = errorMessage(e, 'Restore failed')
      restoring.value = null
      return
    }

    // Ignore a late response if the user navigated away or a newer edit won.
    const isCurrentSong = songId() === restored.id
    const isNewest = !store.current || restored.version >= store.current.version
    if (isCurrentSong && isNewest) {
      store.current = restored
      await onRestored()
    }

    try {
      versions.value = isCurrentSong ? await listVersions(id) : []
    } catch {
      // The restore itself succeeded; clear the cache so reopening retries.
      versions.value = []
      error.value = 'Restored, but could not refresh history'
    } finally {
      restoring.value = null
    }
  }

  return {
    versions,
    open,
    loading,
    restoring,
    error,
    notice,
    favorites,
    reset,
    toggle,
    toggleFavorite,
    copyLink,
    fork,
    restore,
  }
}
