<script setup lang="ts">
import { ref, onMounted, onBeforeUnmount } from 'vue'
import { useRouter } from 'vue-router'
import { useAuthStore } from '../stores/auth'
import { useSettingsStore } from '../stores/settings'
import { apiDownload, apiGet, apiPost } from '../api/client'
import type { GlobalSettingsUpdate } from '../api/settings'
import AppNotice from '../components/AppNotice.vue'
import { apiBase, getServerUrl, isNativeApp } from '../api/server'
import { useAppUpdate } from '../composables/useAppUpdate'
import { confirmAction } from '../composables/useConfirmDialog'

// Baked in at build time from the release tag; "dev" marks a local build.
const appVersion = import.meta.env.VITE_APP_VERSION || 'dev'

interface EditableSettings {
  font: string
  font_size: number
  double_column: boolean
  display_mode: string
  transpose: number
}

const nativeApp = isNativeApp()
const serverUrl = getServerUrl()
// Links to server pages must name the server in the Android app.
const serverBase = apiBase()

const router = useRouter()
const auth = useAuthStore()
const settingsStore = useSettingsStore()
const backups = ref<{ filename: string; size: number; created_at: string }[]>([])
const loadingBackups = ref(false)
const restoring = ref(false)
const backingUp = ref(false)
const message = ref('')
const saved = ref(false)
const error = ref('')
let savedTimer: ReturnType<typeof setTimeout> | null = null
let initial: EditableSettings | null = null
const appUpdate = useAppUpdate()
const checkingUpdate = ref(false)
const updateResult = ref('')
const updateError = ref('')
const savingSpotifyLookup = ref(false)
const spotifyLookupSaved = ref(false)
const spotifyLookupError = ref('')
let spotifyLookupSavedTimer: ReturnType<typeof setTimeout> | null = null

function snapshotSettings(): EditableSettings | null {
  const current = settingsStore.settings
  if (!current) return null
  return {
    font: current.font,
    font_size: current.font_size,
    double_column: current.double_column,
    display_mode: current.display_mode,
    transpose: current.transpose,
  }
}

/**
 * The display form edits the store object in place, and a settings update
 * replaces that object with the server's reply. These two helpers carry the
 * form's unsaved values across such an update so they are not lost.
 */
function unsavedDisplayEdits(): Partial<EditableSettings> {
  const current = snapshotSettings()
  if (!current || !initial) return {}
  const base = initial
  const keys = Object.keys(current) as (keyof EditableSettings)[]
  return Object.fromEntries(
    keys.filter((key) => current[key] !== base[key]).map((key) => [key, current[key]]),
  )
}

function reapplyDisplayEdits(edits: Partial<EditableSettings>) {
  if (settingsStore.settings) Object.assign(settingsStore.settings, edits)
}

function showSaved() {
  saved.value = true
  if (savedTimer) clearTimeout(savedTimer)
  savedTimer = setTimeout(() => {
    saved.value = false
    savedTimer = null
  }, 2000)
}

function showSpotifyLookupSaved() {
  spotifyLookupSaved.value = true
  if (spotifyLookupSavedTimer) clearTimeout(spotifyLookupSavedTimer)
  spotifyLookupSavedTimer = setTimeout(() => {
    spotifyLookupSaved.value = false
    spotifyLookupSavedTimer = null
  }, 2000)
}

onBeforeUnmount(() => {
  if (savedTimer) clearTimeout(savedTimer)
  if (spotifyLookupSavedTimer) clearTimeout(spotifyLookupSavedTimer)
})

onMounted(async () => {
  try {
    await settingsStore.fetchSettings()
    initial = snapshotSettings()
  } catch (e: unknown) {
    error.value = e instanceof Error ? e.message : 'Failed to load settings'
  }
})

async function logout() {
  await auth.logout()
  router.push('/login')
}

async function saveSettings() {
  saved.value = false
  error.value = ''
  const current = snapshotSettings()
  if (!current) return
  if (!initial) initial = current
  const update: GlobalSettingsUpdate = {}
  if (current.font !== initial.font) update.font = current.font
  if (current.font_size !== initial.font_size) update.font_size = current.font_size
  if (current.double_column !== initial.double_column) {
    update.double_column = current.double_column
  }
  if (current.display_mode !== initial.display_mode) {
    update.display_mode = current.display_mode
  }
  if (current.transpose !== initial.transpose) update.transpose = current.transpose
  if (!Object.keys(update).length) {
    showSaved()
    return
  }
  try {
    await settingsStore.updateSettings(update)
    initial = snapshotSettings()
    showSaved()
  } catch (e: unknown) {
    error.value = e instanceof Error ? e.message : 'Could not save settings'
  }
}

async function saveSpotifyLookup(event: Event) {
  const input = event.target as HTMLInputElement
  const enabled = input.checked
  savingSpotifyLookup.value = true
  spotifyLookupSaved.value = false
  spotifyLookupError.value = ''
  const edits = unsavedDisplayEdits()
  try {
    await settingsStore.updateSettings({ find_spotify_links: enabled })
    showSpotifyLookupSaved()
  } catch (e: unknown) {
    // The box must show the setting the server kept, not the failed click.
    input.checked = !enabled
    spotifyLookupError.value =
      e instanceof Error ? e.message : 'Could not save the setting. Try again.'
  } finally {
    reapplyDisplayEdits(edits)
    savingSpotifyLookup.value = false
  }
}

async function checkForUpdates() {
  checkingUpdate.value = true
  updateResult.value = ''
  updateError.value = ''
  try {
    const found = await appUpdate.checkNow()
    updateResult.value = found
      ? `Version ${found.version} is available. Install it from the banner above.`
      : 'Songbook is up to date.'
  } catch (e: unknown) {
    updateError.value = e instanceof Error ? e.message : 'Could not check for updates.'
  } finally {
    checkingUpdate.value = false
  }
}

async function listBackups() {
  loadingBackups.value = true
  try {
    backups.value = await apiGet('/api/backup/list')
  } catch {
    backups.value = []
  } finally {
    loadingBackups.value = false
  }
}

async function createBackup() {
  backingUp.value = true
  message.value = ''
  try {
    const result = await apiPost<{ filename: string }>('/api/backup/create')
    message.value = `Backup created: ${result.filename}`
    await listBackups()
  } catch (e: unknown) {
    message.value = e instanceof Error ? e.message : 'Backup failed'
  } finally {
    backingUp.value = false
  }
}

async function downloadBackup(filename: string) {
  try {
    const blob = await apiDownload(`/api/backup/download/${encodeURIComponent(filename)}`)
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    a.click()
    URL.revokeObjectURL(url)
  } catch (e: unknown) {
    message.value = e instanceof Error ? e.message : 'Download failed'
  }
}

async function restoreBackup(filename: string) {
  const confirmed = await confirmAction({
    title: 'Restore this backup?',
    message: `All current data will be overwritten with ${filename}. This cannot be undone.`,
    confirmLabel: 'Restore',
    danger: true,
  })
  if (!confirmed) return
  restoring.value = true
  message.value = ''
  try {
    const result = await apiPost<{ message: string }>(
      `/api/backup/restore?filename=${encodeURIComponent(filename)}`,
    )
    message.value = result.message
  } catch (e: unknown) {
    message.value = e instanceof Error ? e.message : 'Restore failed'
  } finally {
    restoring.value = false
  }
}
</script>

<template>
  <div class="settings-page">
    <h1>Settings</h1>

    <AppNotice v-if="error" type="error" :message="error" />

    <section class="section">
      <h2>Display Settings</h2>
      <div v-if="settingsStore.settings" class="display-settings">
        <div class="setting-row">
          <label>Font:</label>
          <select v-model="settingsStore.settings.font" class="input">
            <option value="DejaVu Sans Mono">DejaVu Sans Mono</option>
            <option value="DejaVu Sans">DejaVu Sans</option>
            <option value="DejaVu">DejaVu</option>
          </select>
        </div>
        <div class="setting-row">
          <label>Font Size:</label>
          <input
            v-model.number="settingsStore.settings.font_size"
            type="number"
            min="6"
            max="20"
            class="input-num"
          />
        </div>
        <div class="setting-row">
          <label>Display Mode:</label>
          <select v-model="settingsStore.settings.display_mode" class="input">
            <option value="above">Chords Above Lyrics</option>
            <option value="inline">Chords Inline</option>
          </select>
        </div>
        <div class="setting-row">
          <label>Double Column:</label>
          <input v-model="settingsStore.settings.double_column" type="checkbox" />
        </div>
        <div class="setting-row">
          <label>Transposition:</label>
          <div class="transpose-control">
            <button
              @click="
                settingsStore.settings.transpose = Math.max(
                  -11,
                  settingsStore.settings.transpose - 1,
                )
              "
              class="ctrl-btn"
            >
              &minus;
            </button>
            <span class="ctrl-label"
              >{{ settingsStore.settings.transpose > 0 ? '+' : ''
              }}{{ settingsStore.settings.transpose }}</span
            >
            <button
              @click="
                settingsStore.settings.transpose = Math.min(
                  11,
                  settingsStore.settings.transpose + 1,
                )
              "
              class="ctrl-btn"
            >
              +
            </button>
            <button
              v-if="settingsStore.settings.transpose !== 0"
              @click="settingsStore.settings.transpose = 0"
              class="ctrl-btn ctrl-reset"
            >
              Reset
            </button>
          </div>
        </div>
        <button @click="saveSettings" class="btn-primary">Save</button>
        <span v-if="saved" class="saved-msg">Saved!</span>
      </div>
    </section>

    <section v-if="settingsStore.settings" class="section spotify-lookup">
      <h2>Spotify Links</h2>
      <label class="setting-row">
        <input
          type="checkbox"
          :checked="settingsStore.settings.find_spotify_links"
          :disabled="savingSpotifyLookup"
          @change="saveSpotifyLookup"
        />
        Find Spotify links for new and imported songs
      </label>
      <p>
        Looks the song up in this server's song catalog. A link is added only when the title and
        artist match one track; a link you add yourself is never replaced.
      </p>
      <span v-if="spotifyLookupSaved" class="saved-msg" role="status">Saved!</span>
      <AppNotice v-if="spotifyLookupError" type="error" :message="spotifyLookupError" />
    </section>

    <section v-if="nativeApp" class="section">
      <h2>Server</h2>
      <p>
        Connected to <strong class="server-url">{{ serverUrl }}</strong>
      </p>
      <router-link to="/server" class="btn-secondary change-server">Change server</router-link>
    </section>

    <section v-if="nativeApp" class="section app-updates">
      <h2>App Updates</h2>
      <p>Songbook checks GitHub for a new version when it starts.</p>
      <button @click="checkForUpdates" class="btn-secondary" :disabled="checkingUpdate">
        {{ checkingUpdate ? 'Checking…' : 'Check for updates' }}
      </button>
      <p v-if="updateResult" role="status">{{ updateResult }}</p>
      <AppNotice v-if="updateError" type="error" :message="updateError" />
    </section>

    <section class="section">
      <h2>Account</h2>
      <p>You are signed in.</p>
      <button @click="logout" class="btn-secondary">Sign Out</button>
    </section>

    <section class="section">
      <h2>Import</h2>
      <p>
        Paste a URL from <strong>Ultimate Guitar</strong>, <strong>supermusic.sk</strong> or
        <strong>pisnicky-akordy.cz</strong> on the Songs page to import a song. If a site shows a
        browser check, copy the song text and paste it instead.
      </p>
    </section>

    <section class="section">
      <h2>Export</h2>
      <p>
        View any song or songbook and click <strong>Print PDF</strong> to generate a formatted PDF.
      </p>
    </section>

    <section class="section">
      <h2>Mobile App</h2>
      <p>
        Songbook is a <strong>PWA</strong> — open it in your browser and install to home screen for
        an app-like experience.
      </p>
      <p>For Android APK: run <code>npx cap build android</code> in the frontend directory.</p>
    </section>

    <section class="section">
      <h2>Backup & Restore</h2>
      <p>
        Automated daily backups are stored on the server. Manual backups can be created and restored
        below.
      </p>
      <div class="backup-actions">
        <button @click="createBackup" class="btn-secondary" :disabled="backingUp">
          {{ backingUp ? 'Creating...' : 'Create Backup' }}
        </button>
        <button @click="listBackups" class="btn-secondary">
          {{ loadingBackups ? 'Loading...' : 'List Backups' }}
        </button>
      </div>
      <div v-if="message" class="backup-msg">{{ message }}</div>
      <div v-if="backups.length" class="backup-list">
        <div v-for="b in backups" :key="b.filename" class="backup-item">
          <span class="backup-name">{{ b.filename }}</span>
          <span class="backup-size">({{ (b.size / 1024).toFixed(1) }} KB)</span>
          <div class="backup-actions-inline">
            <button @click="downloadBackup(b.filename)" class="btn-sm">Download</button>
            <button
              @click="restoreBackup(b.filename)"
              class="btn-sm btn-danger-sm"
              :disabled="restoring"
            >
              Restore
            </button>
          </div>
        </div>
      </div>
    </section>

    <section class="section about">
      <h2>Songbook</h2>
      <p class="app-version">Version {{ appVersion }}</p>
      <p>Built with FastAPI, PostgreSQL, Vue 3. ChordPro format. Versioned songs. PDF export.</p>
      <p class="links">
        <a :href="`${serverBase}/api/docs`" target="_blank">API Docs (Swagger)</a>
        <a :href="`${serverBase}/api/health`" target="_blank">Health Check</a>
      </p>
    </section>
  </div>
</template>

<style scoped>
.settings-page {
  max-width: 700px;
}
h1 {
  font-size: 1.4rem;
  margin-bottom: 1.5rem;
}
.section {
  margin-bottom: 2rem;
}
.section h2 {
  font-size: 1.1rem;
  margin-bottom: 0.5rem;
  padding-bottom: 0.25rem;
  border-bottom: 1px solid var(--border);
}
.section p {
  margin: 0.5rem 0;
  color: var(--text);
  font-size: 0.9rem;
}
code {
  background: var(--surface);
  padding: 0.1rem 0.3rem;
  border-radius: 3px;
}
.display-settings {
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
}
.setting-row {
  display: flex;
  align-items: center;
  gap: 0.75rem;
  font-size: 0.9rem;
}
.setting-row label {
  min-width: 120px;
  color: var(--text);
}
.input {
  padding: 0.4rem 0.5rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 4px;
  color: var(--text);
  font-size: 0.85rem;
}
.input-num {
  width: 60px;
  padding: 0.4rem 0.5rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 4px;
  color: var(--text);
  font-size: 0.85rem;
}
.transpose-control {
  display: flex;
  align-items: center;
  gap: 0.35rem;
}
.ctrl-btn {
  background: var(--surface);
  border: 1px solid var(--border);
  color: var(--text);
  padding: 0.25rem 0.5rem;
  border-radius: 3px;
  cursor: pointer;
  font-size: 0.85rem;
  font-family: inherit;
}
.ctrl-btn:hover {
  border-color: var(--accent);
}
.ctrl-label {
  font-size: 0.85rem;
  color: var(--text-muted);
  min-width: 40px;
  text-align: center;
}
.ctrl-reset {
  font-size: 0.75rem;
  color: var(--text-muted);
}
.btn-primary {
  padding: 0.5rem 1rem;
  background: var(--accent);
  color: #fff;
  border: none;
  border-radius: 4px;
  cursor: pointer;
  font-size: 0.85rem;
  align-self: flex-start;
}
.saved-msg {
  color: var(--accent);
  font-size: 0.85rem;
}
.btn-secondary {
  padding: 0.4rem 0.8rem;
  background: var(--surface);
  border: 1px solid var(--border);
  color: var(--text);
  border-radius: 4px;
  cursor: pointer;
}
.change-server {
  display: inline-block;
  text-decoration: none;
}
.links {
  display: flex;
  gap: 1rem;
}
.links a {
  color: var(--accent);
  text-decoration: none;
  font-size: 0.85rem;
}
.backup-actions {
  display: flex;
  gap: 0.5rem;
  margin: 0.5rem 0;
}
.backup-msg {
  margin: 0.5rem 0;
  padding: 0.5rem;
  background: var(--hover);
  border-radius: 4px;
  font-size: 0.85rem;
}
.backup-list {
  display: flex;
  flex-direction: column;
  gap: 0.35rem;
  margin-top: 0.5rem;
}
.backup-item {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  font-size: 0.85rem;
  padding: 0.35rem 0;
}
.backup-name {
  font-family: monospace;
  font-size: 0.8rem;
}
.backup-size {
  color: var(--text-muted);
  font-size: 0.8rem;
}
.backup-actions-inline {
  margin-left: auto;
  display: flex;
  gap: 0.35rem;
}
.btn-sm {
  padding: 0.2rem 0.5rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 3px;
  cursor: pointer;
  font-size: 0.75rem;
  color: var(--text);
  text-decoration: none;
}
.btn-danger-sm {
  color: var(--danger);
  border-color: var(--danger);
}
</style>
