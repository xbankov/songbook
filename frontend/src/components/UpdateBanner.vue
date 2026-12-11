<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import {
  checkForUpdateOnce,
  INSTALL_NOT_ALLOWED,
  installUpdate,
  openInstallSettings,
  type AvailableUpdate,
  type InstallProgress,
} from '../api/updates'

const update = ref<AvailableUpdate | null>(null)
const progress = ref<InstallProgress | null>(null)
const busy = ref(false)
const needsPermission = ref(false)
const error = ref('')

onMounted(async () => {
  update.value = await checkForUpdateOnce()
})

function formatSize(bytes: number): string {
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function errorMessage(e: unknown): string {
  return e instanceof Error && e.message ? e.message : 'The update could not be installed.'
}

const status = computed(() => {
  if (!update.value) return ''
  if (progress.value?.stage === 'installing') return 'Confirm the update in the Android dialog.'
  if (progress.value?.stage === 'downloading') {
    const percent = progress.value.percent
    return `Downloading version ${update.value.version}${percent === undefined ? '…' : ` ${percent}%`}`
  }
  if (busy.value) return `Downloading version ${update.value.version}…`
  return `Version ${update.value.version} is available.`
})

async function install() {
  if (!update.value || busy.value) return
  busy.value = true
  needsPermission.value = false
  error.value = ''
  try {
    await installUpdate(update.value, (p) => {
      progress.value = p
    })
  } catch (e: unknown) {
    console.warn('Update install failed', e)
    if ((e as { code?: unknown } | null)?.code === INSTALL_NOT_ALLOWED) {
      needsPermission.value = true
    } else {
      error.value = errorMessage(e)
    }
  } finally {
    busy.value = false
    progress.value = null
  }
}

async function openSettings() {
  try {
    await openInstallSettings()
  } catch (e: unknown) {
    console.warn('Could not open the install settings', e)
    error.value = errorMessage(e)
  }
}
</script>

<template>
  <div v-if="update" class="update-banner">
    <div class="message">
      <span role="status">{{ status }}</span>
      <span v-if="needsPermission" class="hint">
        Android needs your permission before Songbook can install updates. Open settings, allow
        "Install unknown apps" for Songbook, then tap Update again.
      </span>
      <span v-if="error" class="hint error" role="alert">{{ error }}</span>
    </div>
    <div v-if="!busy" class="actions">
      <button v-if="needsPermission" type="button" class="btn-secondary" @click="openSettings">
        Open settings
      </button>
      <!-- Nothing downloads until the user asks for it. -->
      <button type="button" class="btn-primary" @click="install">
        Update ({{ formatSize(update.apkSize) }})
      </button>
      <button type="button" class="btn-secondary" @click="update = null">Later</button>
    </div>
  </div>
</template>

<style scoped>
.update-banner {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  margin: 0.75rem 0;
  padding: 0.6rem 0.8rem;
  border: 1px solid var(--accent);
  border-radius: 4px;
  background: var(--surface);
  color: var(--text);
  font-size: 0.9rem;
}
.message {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
}
.hint {
  font-size: 0.85rem;
  color: var(--text-muted);
}
.hint.error {
  color: var(--danger);
}
.actions {
  display: flex;
  gap: 0.5rem;
}
.btn-primary,
.btn-secondary {
  padding: 0.45rem 0.9rem;
  border-radius: 4px;
  cursor: pointer;
  font-size: 0.85rem;
}
.btn-primary {
  background: var(--accent);
  color: #1a1a1a;
  border: 1px solid var(--accent);
  font-weight: 700;
}
.btn-secondary {
  background: var(--surface);
  color: var(--text);
  border: 1px solid var(--border);
}
@media print {
  .update-banner {
    display: none !important;
  }
}
</style>
