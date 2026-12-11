<script setup lang="ts">
import { ref, watch } from 'vue'
import NavBar from './components/NavBar.vue'
import AppNotice from './components/AppNotice.vue'
import UpdateBanner from './components/UpdateBanner.vue'
import { useTheme } from './composables/useTheme'
import { useSettingsStore } from './stores/settings'
import { useAuthStore } from './stores/auth'
import { isNativeApp } from './api/server'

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
    }
  },
  { immediate: true },
)
</script>

<template>
  <NavBar />
  <main class="main-content">
    <UpdateBanner v-if="checkUpdates" />
    <AppNotice v-if="settingsError" class="settings-notice" type="error" :message="settingsError" />
    <router-view />
  </main>
</template>

<style scoped>
.main-content {
  max-width: 960px;
  margin: 0 auto;
  padding: 1rem;
}
@media print {
  .settings-notice {
    display: none !important;
  }
}
</style>
