import { ref } from 'vue'
import { checkForUpdateNow, checkForUpdateOnce, type AvailableUpdate } from '../api/updates'

// Shared by the update banner and the Settings page, so a release found by a
// manual check is offered in the banner, with its install steps.
const offered = ref<AvailableUpdate | null>(null)

/** The release offered to the user, and the ways to find or dismiss one. */
export function useAppUpdate() {
  /** The silent check at launch. It never replaces a release found meanwhile. */
  async function checkOnLaunch(): Promise<void> {
    const found = await checkForUpdateOnce()
    if (found && !offered.value) offered.value = found
  }

  /** A check the user asked for. Throws an error with a message to show. */
  async function checkNow(): Promise<AvailableUpdate | null> {
    const found = await checkForUpdateNow()
    offered.value = found
    return found
  }

  function dismiss(): void {
    offered.value = null
  }

  return { update: offered, checkOnLaunch, checkNow, dismiss }
}
