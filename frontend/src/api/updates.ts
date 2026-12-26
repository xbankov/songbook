/**
 * Update check for the Android app.
 *
 * The app is installed from GitHub Releases, so it asks GitHub directly
 * whether a newer release exists. The Songbook server is not involved. The
 * check never gets in the way of using the app: any failure is logged and
 * treated as "no update".
 */
import { registerPlugin, type PluginListenerHandle } from '@capacitor/core'

const REPOSITORY = 'xbankov/songbook'
const LATEST_RELEASE_URL = `https://api.github.com/repos/${REPOSITORY}/releases/latest`
// Assets must come from this repository's releases. Anything else in the
// answer is ignored, because the APK is later installed on the device.
const DOWNLOAD_PREFIX = `https://github.com/${REPOSITORY}/releases/download/`
const CACHE_KEY = 'update_check'
// GitHub allows 60 unauthenticated requests per hour per address. Asking at
// most every few hours keeps the app far below that, however often it opens.
export const CHECK_INTERVAL_MS = 6 * 60 * 60 * 1000
const REQUEST_TIMEOUT_MS = 10_000

export interface InstalledVersion {
  versionName: string
  versionCode: number
}

export interface AvailableUpdate {
  version: string
  releaseUrl: string
  apkUrl: string
  apkSize: number
  checksumUrl: string
}

/** Progress of an install, reported by the native plugin. */
export type InstallProgress = { stage: 'downloading'; percent?: number } | { stage: 'installing' }

/** Error code from the plugin when Android does not let the app install APKs yet. */
export const INSTALL_NOT_ALLOWED = 'INSTALL_NOT_ALLOWED'

interface UpdaterPlugin {
  getVersion(): Promise<InstalledVersion>
  installRelease(options: { url: string; checksumUrl: string }): Promise<void>
  openInstallSettings(): Promise<void>
  addListener(
    eventName: 'updateProgress',
    listener: (progress: InstallProgress) => void,
  ): Promise<PluginListenerHandle>
}

interface CachedCheck {
  checkedAt: number
  update: AvailableUpdate | null
}

interface ReleaseAsset {
  name?: unknown
  size?: unknown
  browser_download_url?: unknown
}

const Updater = registerPlugin<UpdaterPlugin>('Updater')

/** Numeric parts of a version such as "v2.1.0" or "2.1", or null if it is not one. */
export function parseVersion(text: string): number[] | null {
  const match = /^v?(\d+(?:\.\d+)*)$/.exec(text.trim())
  return match ? match[1].split('.').map(Number) : null
}

/** True when `candidate` is a higher version than `installed`; "2.1" equals "2.1.0". */
export function isNewer(candidate: number[], installed: number[]): boolean {
  for (let i = 0; i < Math.max(candidate.length, installed.length); i++) {
    const a = candidate[i] ?? 0
    const b = installed[i] ?? 0
    if (a !== b) return a > b
  }
  return false
}

function findAsset(assets: ReleaseAsset[], name: string): ReleaseAsset | undefined {
  return assets.find(
    (asset) =>
      asset.name === name &&
      typeof asset.browser_download_url === 'string' &&
      asset.browser_download_url.startsWith(DOWNLOAD_PREFIX),
  )
}

/**
 * Read the release from GitHub's answer. Returns null, with a warning, when
 * it lacks the signed APK or its checksum, so a broken release is skipped
 * instead of offered.
 */
export function parseRelease(body: unknown): AvailableUpdate | null {
  const release = body as { tag_name?: unknown; html_url?: unknown; assets?: unknown } | null
  const tag = release?.tag_name
  if (typeof tag !== 'string' || !parseVersion(tag)) {
    console.warn('Latest release has no usable version tag', tag)
    return null
  }
  const assets = Array.isArray(release?.assets) ? (release.assets as ReleaseAsset[]) : []
  const apkName = `songbook-${tag}.apk`
  const apk = findAsset(assets, apkName)
  const checksum = findAsset(assets, `${apkName}.sha256`)
  if (!apk || !checksum || typeof apk.size !== 'number' || apk.size <= 0) {
    console.warn(`Release ${tag} has no ${apkName} with a checksum; skipping it`)
    return null
  }
  const releaseUrl =
    typeof release?.html_url === 'string' &&
    release.html_url.startsWith(`https://github.com/${REPOSITORY}/releases/`)
      ? release.html_url
      : `https://github.com/${REPOSITORY}/releases/tag/${encodeURIComponent(tag)}`
  return {
    version: tag.replace(/^v/, ''),
    releaseUrl,
    apkUrl: apk.browser_download_url as string,
    apkSize: apk.size,
    checksumUrl: checksum.browser_download_url as string,
  }
}

/** Ask GitHub for the latest release. Returns null when there is none yet. */
export async function fetchLatestRelease(
  fetchImpl: typeof fetch = fetch,
): Promise<AvailableUpdate | null> {
  const response = await fetchImpl(LATEST_RELEASE_URL, {
    headers: { Accept: 'application/vnd.github+json' },
    signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
  })
  if (response.status === 404) return null
  if (!response.ok) {
    throw new Error(`GitHub answered ${response.status} for the latest release`)
  }
  return parseRelease(await response.json())
}

function readCache(): CachedCheck | null {
  const raw = localStorage.getItem(CACHE_KEY)
  if (!raw) return null
  try {
    const cached = JSON.parse(raw) as Partial<CachedCheck> | null
    return typeof cached?.checkedAt === 'number' ? (cached as CachedCheck) : null
  } catch (e: unknown) {
    console.warn('Ignoring an unreadable update check cache', e)
    return null
  }
}

function writeCache(update: AvailableUpdate | null, now: number): void {
  const cached: CachedCheck = { checkedAt: now, update }
  localStorage.setItem(CACHE_KEY, JSON.stringify(cached))
}

export interface CheckOptions {
  fetchImpl?: typeof fetch
  getVersion?: () => Promise<InstalledVersion>
  now?: number
  online?: boolean
}

/**
 * The newer release to offer, or null. Uses the last answer from GitHub when
 * it is recent, and skips the network when the device is offline.
 */
export async function checkForUpdate(options: CheckOptions = {}): Promise<AvailableUpdate | null> {
  const {
    fetchImpl = fetch,
    getVersion = () => Updater.getVersion(),
    now = Date.now(),
    online = navigator.onLine,
  } = options
  try {
    const installed = parseVersion((await getVersion()).versionName)
    if (!installed) return null

    let update: AvailableUpdate | null
    const cached = readCache()
    if (cached && now >= cached.checkedAt && now - cached.checkedAt < CHECK_INTERVAL_MS) {
      update = cached.update
    } else if (!online) {
      return null
    } else {
      update = await fetchLatestRelease(fetchImpl)
      writeCache(update, now)
    }
    return newerThanInstalled(update, installed)
  } catch (e: unknown) {
    // Offline, GitHub down or rate limited: the app works without updates.
    console.warn('Update check failed', e)
    return null
  }
}

function newerThanInstalled(
  update: AvailableUpdate | null,
  installed: number[],
): AvailableUpdate | null {
  const latest = update && parseVersion(update.version)
  return latest && isNewer(latest, installed) ? update : null
}

/**
 * Ask GitHub now, ignoring the cached answer, because the user asked for it.
 * Unlike the check at launch, a failure is thrown with a message the user
 * can act on.
 */
export async function checkForUpdateNow(
  options: CheckOptions = {},
): Promise<AvailableUpdate | null> {
  const {
    fetchImpl = fetch,
    getVersion = () => Updater.getVersion(),
    now = Date.now(),
    online = navigator.onLine,
  } = options
  if (!online) {
    throw new Error('You are offline. Connect to the internet and try again.')
  }
  let versionName: string
  try {
    versionName = (await getVersion()).versionName
  } catch (e: unknown) {
    console.warn('Could not read the installed version', e)
    throw new Error('Could not read the installed version of Songbook.')
  }
  const installed = parseVersion(versionName)
  if (!installed) {
    throw new Error(`This build (${versionName}) is not a release, so it cannot be updated.`)
  }
  let update: AvailableUpdate | null
  try {
    update = await fetchLatestRelease(fetchImpl)
  } catch (e: unknown) {
    console.warn('Update check failed', e)
    throw new Error('Could not reach GitHub to check for updates. Try again later.')
  }
  writeCache(update, now)
  return newerThanInstalled(update, installed)
}

let launchCheck: Promise<AvailableUpdate | null> | null = null

/** Run the update check once per app launch; later calls share the result. */
export function checkForUpdateOnce(): Promise<AvailableUpdate | null> {
  launchCheck ??= checkForUpdate()
  return launchCheck
}

/**
 * Download, verify and install `update`. The plugin checks the APK against
 * its `.sha256` file before Android's install dialog opens. Rejects with the
 * plugin's error, whose `code` tells what failed.
 */
export async function installUpdate(
  update: AvailableUpdate,
  onProgress: (progress: InstallProgress) => void,
): Promise<void> {
  const listener = await Updater.addListener('updateProgress', onProgress)
  try {
    await Updater.installRelease({ url: update.apkUrl, checksumUrl: update.checksumUrl })
  } finally {
    await listener.remove()
  }
}

/** Open the Android screen where the user lets the app install updates. */
export function openInstallSettings(): Promise<void> {
  return Updater.openInstallSettings()
}
