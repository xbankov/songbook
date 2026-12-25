<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import NavBar from './components/NavBar.vue'
import ConfirmDialog from './components/ConfirmDialog.vue'
import AppNotice from './components/AppNotice.vue'
import UpdateBanner from './components/UpdateBanner.vue'
import { useTheme } from './composables/useTheme'
import { useSettingsStore } from './stores/settings'
import { useAuthStore } from './stores/auth'
import { isNativeApp } from './api/server'
import { librarySync } from './localStore/librarySync'

const settingsStore = useSettingsStore()
const auth = useAuthStore()
const settingsError = ref('')
useTheme()
// Only the Android app is installed from GitHub Releases; the web app is
// updated with the server.
const checkUpdates = isNativeApp()

watch(
  () => auth.isAuthenticated,
  (authenticated) => {
    if (authenticated) {
      settingsError.value = ''
      settingsStore.fetchSettings().catch((e: unknown) => {
        settingsError.value = e instanceof Error ? e.message : 'Could not load settings'
      })
      // Keeps a copy of the library on the device for reading offline.
      void librarySync.refresh()
    }
  },
  { immediate: true },
)

// Changes made while the device was offline are fetched once it is back.
function refreshWhenOnline() {
  if (auth.isAuthenticated) void librarySync.refresh()
}
onMounted(() => {
  window.addEventListener('online', refreshWhenOnline)
})
onBeforeUnmount(() => {
  window.removeEventListener('online', refreshWhenOnline)
})
</script>

<template>
  <NavBar />
  <main class="main-content">
    <UpdateBanner v-if="checkUpdates" />
    <AppNotice v-if="settingsError" class="settings-notice" type="error" :message="settingsError" />
    <AppNotice
      v-if="librarySync.state.error"
      class="library-sync-notice"
      type="error"
      :message="librarySync.state.error"
    />
    <router-view />
  </main>
  <ConfirmDialog />
</template>

<style scoped>
.main-content {
  max-width: 960px;
  margin: 0 auto;
  padding: 1rem;
}
@media print {
  .settings-notice,
  .library-sync-notice {
    display: none !important;
  }
}
</style>
